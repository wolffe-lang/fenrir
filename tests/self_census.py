#!/usr/bin/env python3
"""fenrir on its own source, with the host I/O it cannot yet compile stubbed in a copy (fenrir#44, stage 6).

fenrir's core lacks the host builtins of `[os.host.sigs]` that its own drivers call (reading and writing files,
spawning the assembler, its arguments). Everything else of its source is in the core. This step makes that a gate:

1. It copies `src/` and writes, into each module that calls such a builtin, one `zz_host_stubs.lu`: a private
   function of the builtin's name and `[os.host.sigs]` signature (read from the staged specification) answering a
   plain value. Before compiling anything it proves the copy's shape: the copy differs from `src/` only by those
   added files, none changed, none removed. It prints the shape and fails on anything else.
2. `--emit=typed`, `--emit=fir` and `--emit=asm` of the copy's `main.lu` each exit 0; time and peak memory printed.
3. Four smokes run fenrir's self-compiled FIR on fenrir's interpreter, each from its own copy, where `env_args`
   answers fixed arguments and, for the views, `fs_read_text` in front and types answers a fixed program:
   `--version`, and `--emit=tokens|ast|typed` of that program, each equal to the real fenrir's output.

With --native (Linux, the backend's `self-native` part) the same four copies are built with `fenrir build`, so
fenrir's whole source is assembled and linked, and each executable runs in place of the interpreter; steps 1 and 2
are ci/check's and are not repeated. Each smoke is three rows:
- self-native-build-NAME: the build exits 0 (time and fenrir's own peak printed);
- self-native-units-NAME: its unit report (FENRIR_UNIT_REPORT=1) holds 80 to 110 units of whole functions in
  order, none over 20,000 lines, and a unit whose functions pass the 10,000-line target holds one function alone;
- self-native-smoke-NAME: the executable's exit, stdout and stderr equal the real fenrir's.
A build that fails stops the leg: each later row is a FAIL that says it did not run.

  self_census.py --compiler FENRIR --out DIR [--native]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / '.wolf-bin/reference/spec/11-os.md'
PROGRAM = 'fn main() {\n    let x = [1, 2, 3]\n    print("{x.len} \\u{e9}")\n}\n'
PLAIN = {'str': '""', 'int': '0', 'bool': 'false', '()': ''}
STUB = 'zz_host_stubs.lu'
# The native leg's bounds on fenrir's own unit report: 93 units of whole functions at the default target when
# measured (clef#39), the largest one function of about 19,300 lines.
UNITS_LOW, UNITS_HIGH, UNIT_CEILING, UNIT_TARGET = 80, 110, 20000, 10000


def core_prelude():
    text = (ROOT / 'src/resolve/resolve.lu').read_text()
    m = re.search(r'^fn core_prelude\(\) -> List\[str\] \{ \[(.*?)\] \}', text, re.S | re.M)
    return set(re.findall(r'"(\w+)"', m.group(1)))


def signatures():
    """Each `[os.host.sigs]` builtin's parameter types and result, from the specification's signature list."""
    sigs = {}
    for line in SPEC.read_text().splitlines():
        m = re.match(r'^(\w+)\(([^)]*)\) -> (.+)$', line)
        if m:
            params = [p.strip() for p in m.group(2).split(',') if p.strip()]
            sigs.setdefault(m.group(1), (params, m.group(3).strip()))
    return sigs


def plain(result):
    ok = result.split(' ! ')[0].strip()
    if ok in PLAIN:
        return PLAIN[ok]
    if re.fullmatch(r'List\[\w+\]', ok):
        return ok + '()'
    return None


def literal(text):
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('{', '{{').replace('}', '}}') + '"'


def stubbed_copy(dest, args=None, program=None):
    """Copy src/ to dest and add the stub files; answers {module: [names]}."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(ROOT / 'src', dest)
    core, sigs, added = core_prelude(), signatures(), {}
    for d in [dest] + sorted(p for p in dest.iterdir() if p.is_dir()):
        text = '\n'.join(f.read_text() for f in sorted(d.glob('*.lu')))
        names = sorted(n for n in sigs if n not in core and re.search(r'(?<![\w.])' + n + r'\(', text))
        if not names:
            continue
        lines = ['//! member: true', '', '// Census stubs: the host builtins this module calls, answering plain values.']
        for n in names:
            params, result = sigs[n]
            body = plain(result)
            if body is None:
                raise SystemExit(f'FAIL self-census no plain value for {n} -> {result}')
            if n == 'env_args' and args is not None:
                body = '[' + ', '.join(literal(a) for a in args) + ']'
            if n == 'fs_read_text' and program is not None and d.name in ('front', 'types'):
                body = literal(program)
            head = f'fn {n}(' + ', '.join(f'a{i}: {p}' for i, p in enumerate(params)) + f') -> {result} {{'
            lines += [head] + ([f'    {body}'] if body else []) + ['}']
        (d / STUB).write_text('\n'.join(lines) + '\n')
        added[d.relative_to(dest).as_posix() if d != dest else '(root)'] = names
    return added


def shape(dest):
    """The copy against src/: (added, changed, removed) relative paths."""
    src = ROOT / 'src'
    mine = {p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()}
    theirs = {p.relative_to(src).as_posix() for p in src.rglob('*') if p.is_file()}
    changed = sorted(f for f in mine & theirs if (dest / f).read_bytes() != (src / f).read_bytes())
    return sorted(mine - theirs), changed, sorted(theirs - mine)


def checked(dest, label):
    added, changed, removed = shape(dest)
    stray = [f for f in added if Path(f).name != STUB]
    print(f'self-census shape {label}: added {len(added)} ({", ".join(added)}); changed {len(changed)}; '
          f'removed {len(removed)}', flush=True)
    if stray or changed or removed:
        print(f'FAIL self-census-shape-{label}: stray {stray} changed {changed} removed {removed}', flush=True)
        return False
    return True


def measured(argv, cwd, stdout=subprocess.DEVNULL, env=None):
    """Run argv; answer (exit, seconds, peak MB of that child alone, stderr text)."""
    t = time.time()
    p = subprocess.Popen([str(a) for a in argv], cwd=cwd, stdout=stdout, stderr=subprocess.PIPE, env=env)
    err = p.stderr.read()
    _, status, usage = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    peak = usage.ru_maxrss // (1 << 20) if sys.platform == 'darwin' else usage.ru_maxrss // 1024
    return p.returncode, time.time() - t, peak, err.decode(errors='replace')


def smoke_list(fenrir):
    """(name, the copy's arguments, the copy's program text or None, the real fenrir's argv) for each smoke."""
    smokes = [('version', ['--version'], None, [fenrir, '--version'])]
    for view in ('tokens', 'ast', 'typed'):
        smokes.append((view, [f'--emit={view}', 'probe.lu'], PROGRAM, [fenrir, f'--emit={view}', 'probe.lu']))
    return smokes


def units_problems(err):
    """What the unit report breaks of the leg's bounds, and its largest unit, from a build's stderr."""
    count = re.search(r'^UNITS (\d+)$', err, re.M)
    units = [tuple(int(g) for g in m) for m in
             re.findall(r'^UNIT \d+ functions (\d+)-(\d+) lines (\d+) code (\d+)$', err, re.M)]
    if not units:
        return ['no unit report'], None
    found = []
    if count is None or int(count[1]) != len(units):
        found.append(f'UNITS {count[1] if count else None} for {len(units)} UNIT lines')
    if not UNITS_LOW <= len(units) <= UNITS_HIGH:
        found.append(f'{len(units)} units, outside {UNITS_LOW} to {UNITS_HIGH}')
    if units[0][0] != 0 or any(b[0] != a[1] + 1 for a, b in zip(units, units[1:])):
        found.append('the units do not hold the functions in order, each once')
    found += [f'unit of functions {f}-{l} is {n} lines, over {UNIT_CEILING}' for f, l, n, _ in units if n > UNIT_CEILING]
    found += [f'unit of functions {f}-{l} passes the {UNIT_TARGET}-line target with {c} lines of code and more than '
              f'one function' for f, l, _, c in units if c > UNIT_TARGET and f != l]
    return found, max(units, key=lambda u: u[2])


def native(fenrir, out):
    probe = out / 'probe'
    probe.mkdir(parents=True, exist_ok=True)
    (probe / 'probe.lu').write_text(PROGRAM)
    env = {k: v for k, v in os.environ.items() if not k.startswith('FENRIR_UNIT_')}
    env['FENRIR_UNIT_REPORT'] = '1'
    failures, stopped = 0, None
    for name, args, program, real in smoke_list(fenrir):
        rows = [f'self-native-{row}-{name}' for row in ('build', 'units', 'smoke')]
        if stopped:
            for row in rows:
                print(f'FAIL {row}: not run, the {stopped} build failed', flush=True)
            failures += len(rows)
            continue
        copy = out / name / 'src'
        stubbed_copy(copy, args, program)
        if not checked(copy, name):
            failures += 1
            continue
        built = out / name / f'fenrir-{name}'
        code, secs, peak, err = measured([fenrir, 'build', 'main.lu', '-o', built], copy, env=env)
        (out / name / 'build.stderr').write_text(err)
        other = [line for line in err.splitlines() if not line.startswith('UNIT')]
        print(('PASS' if code == 0 else 'FAIL') + f' {rows[0]} exit={code} secs={secs:.0f} peak_mb={peak}'
              + ('' if code == 0 else f': {" | ".join(other[-3:])[:400]!r}'), flush=True)
        if code != 0:
            for row in rows[1:]:
                print(f'FAIL {row}: not run, its build failed', flush=True)
            failures += len(rows)
            stopped = name
            continue
        found, big = units_problems(err)
        print(('FAIL' if found else 'PASS') + f' {rows[1]} ' + (', '.join(found) if found else
              f'{err.count("UNIT ")} units, the largest {big[2]} lines (functions {big[0]}-{big[1]})'), flush=True)
        failures += bool(found)
        t = time.time()
        r = subprocess.run([str(built)], cwd=probe, capture_output=True, timeout=600)
        took = time.time() - t
        want = subprocess.run([str(a) for a in real], cwd=probe, capture_output=True, timeout=300)
        ok = want.returncode == 0 and (r.returncode, r.stdout, r.stderr) == (0, want.stdout, want.stderr)
        detail = f'({len(want.stdout.splitlines())} lines) secs={took:.1f}'
        if not ok:
            mine, theirs = r.stdout.decode(errors='replace').splitlines(), want.stdout.decode(errors='replace').splitlines()
            k = next((i for i in range(min(len(mine), len(theirs))) if mine[i] != theirs[i]), min(len(mine), len(theirs)))
            detail += (f': exit {r.returncode}, wanted {want.returncode}; first difference at line {k + 1}: '
                       f'native {mine[k] if k < len(mine) else None!r}, real {theirs[k] if k < len(theirs) else None!r}; '
                       f'native stderr {r.stderr[-200:]!r}')
        print(('PASS' if ok else 'FAIL') + f' {rows[2]} {detail}', flush=True)
        failures += not ok
    print(f'self-native: {failures} failed', flush=True)
    return 1 if failures else 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--native', action='store_true')
    a = p.parse_args()
    fenrir, out = a.compiler.resolve(), a.out.resolve()
    if a.native:
        return native(fenrir, out)
    failures = 0

    base = out / 'base' / 'src'
    for module, names in stubbed_copy(base).items():
        print(f'self-census stubs {module}: {" ".join(names)}', flush=True)
    if not checked(base, 'base'):
        return 1
    for mode in ('typed', 'fir', 'asm'):
        code, secs, peak, err = measured([fenrir, f'--emit={mode}', 'main.lu'], base)
        ok = code == 0
        print(('PASS' if ok else 'FAIL') + f' self-census-{mode} exit={code} secs={secs:.2f} peak_mb={peak}'
              + ('' if ok else f': {err.strip()[:240]!r}'), flush=True)
        failures += not ok

    probe = out / 'probe'
    probe.mkdir(parents=True, exist_ok=True)
    (probe / 'probe.lu').write_text(PROGRAM)
    for name, args, program, real in smoke_list(fenrir):
        copy = out / name / 'src'
        stubbed_copy(copy, args, program)
        if not checked(copy, name):
            failures += 1
            continue
        with open(out / name / 'main.fir', 'wb') as fir:
            code, secs, peak, err = measured([fenrir, '--emit=fir', 'main.lu'], copy, fir)
        if code != 0:
            print(f'FAIL self-census-smoke-{name} fir exit={code}: {err.strip()[:240]!r}', flush=True)
            failures += 1
            continue
        r = subprocess.run([str(fenrir), 'interpret', 'main.fir', '--steps', '400000000', '--bytes', str(1 << 30),
                            '--report', 'outcome.txt'], cwd=out / name, capture_output=True, timeout=600)
        want = subprocess.run([str(a) for a in real], cwd=probe, capture_output=True, timeout=300)
        outcome = (out / name / 'outcome.txt').read_text() if (out / name / 'outcome.txt').is_file() else None
        ok = r.returncode == 0 and outcome == 'exit 0\n' and want.returncode == 0 and r.stdout == want.stdout
        print(('PASS' if ok else 'FAIL') + f' self-census-smoke-{name} ({len(want.stdout.splitlines())} lines)'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r} {r.stderr[:160]!r}, '
                               f'wanted {want.stdout[:120]!r}'), flush=True)
        failures += not ok
    print(f'self-census: {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
