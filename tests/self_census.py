#!/usr/bin/env python3
"""fenrir on its own source (fenrir#44, stage 6).

Every construct of fenrir's own source is in its core, the 16 host builtins of `[os.host.sigs]` it calls among them.
The interpreter answers all of them; native code calls the two whose runtime entries are published. This step makes
that a gate:

1. `--emit=typed` and `--emit=fir` of `src/main.lu` as it stands, nothing stubbed, each exit 0; time and peak memory
   printed. `--emit=fir` also names every copy lowering makes at a function's entry (FENRIR_ENTRY_REPORT=1), and they
   must be exactly the pinned list (`self-census-entry-copies`).
2. `--emit=asm` of a copy exits 0. The copy keeps the two published builtins and writes, into each module that calls
   another, one `zz_host_stubs.lu`: a private function of the builtin's name and signature (read from the staged
   specification) answering a plain value. The copy's shape is proved first: it differs from `src/` only by those
   added files, none changed, none removed.
3. Eight smokes run step 1's FIR, fenrir compiled by itself, on fenrir's interpreter. Each gets its arguments after
   `interpret … --` and reads its input from disk: `--version`; `--emit=tokens|ast|typed` of a probe program;
   `--emit=tokens` of fenrir's own `src/types/check.lu`, pinned by its sha256 (a changed file fails
   `self-census-source-pin` by name: check the smoke, then pin the new digest) with the interpreter's charge for it
   bounded (160 MB of the 1 GiB budget); `--emit=fir` of a program pinned by its sha256 whose functions each take four
   `int` parameters and one `List[int]`, with the interpreter's steps for it bounded, so lowering asks whether a
   parameter is only read where a copy can follow and nowhere else; `--emit=typed` of a longer program, its charge
   bounded, so no call copies the whole type checker; and `build` of the probe, which stages files and
   runs the assembler and the linker. Each equals the real fenrir's, the built executable byte for byte.

With --native (Linux, the backend's `self-native` part) one copy keeps `env_args` and `fs_read_text` real, the two
host builtins native code calls (`[abi.native.host]`), and stubs the other 14. `fenrir build` assembles and links it, so
fenrir's whole source is built, and that one executable runs every smoke in place of the interpreter, with the smoke's
own arguments, reading its input from disk (the sixth's program is 20 functions of 40 statements here); steps 1 and 2
are ci/check's and are not repeated. The rows:
- self-native-build: the build exits 0 (time and fenrir's own peak printed);
- self-native-units: its unit report (FENRIR_UNIT_REPORT=1) holds 80 to 110 units of whole functions in
  order, none over 20,000 lines, and a unit whose functions pass the 10,000-line target holds one function alone;
- self-native-smoke-NAME, one a smoke: the executable's exit, stdout and stderr equal the real fenrir's.
A failed build stops the leg: each later row is a FAIL that says it did not run.

  self_census.py --compiler FENRIR --out DIR [--native]
"""
import argparse
import hashlib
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
# The host builtins native code calls; a copy that must build natively stubs the others.
HOST_NATIVE = ('env_args', 'fs_read_text')
# The fifth smoke's input, fenrir's own source, pinned by digest so a later edit cannot change what it compares
# without saying so; and the bound on the interpreter's charge for it, against the smokes' 1 GiB budget.
CHECK_SOURCE = 'src/types/check.lu'
CHECK_SHA256 = '5e3f53e631f0edbd63eef18018a594cdbae2163e9f8462923a442933105c9475'
CHECK_CHARGE = 160000000
SMOKE_BYTES = 1 << 30
# The sixth smoke's input: two functions, each taking four `int` parameters and one `List[int]` over 30 statements
# that only read them, so lowering asks whether each parameter is only read (src/lower/reads.lu) and every question
# walks the whole body. Pinned by digest, with a bound on the interpreter's steps for the self-compiled fenrir's
# `--emit=fir` of it. Steps are the interpreter's own count, the same on every machine. 35,348,567 steps when a
# question was asked of every plain parameter, and 34,603,438 once it was asked only where a copy can follow; then
# 29.5 million of those were verification copying the whole FIR module once per instruction it checked, because
# `instruction` (src/fir/verify.lu) bound a field list and a function out of its module parameter. The bound holds
# only while neither returns.
LOWER_SHA256 = '09e66768c30080d8b49877730fcd8e8eb2ce4ff22d766b15f7b9ce57093676cc'
LOWER_STEPS = 6000000


def lower_program(functions=2, lines=30):
    """The sixth smoke's program text (deterministic)."""
    forms = ['s = s + a * b', 'if a > b {{ s = s + c }} else {{ s = s - d }}', 's = s + xs.len', 's = s + xs[{k}] * c',
             'if xs[0] == d {{ s = s + 1 }}', 's = s - (b + d) / 2', 'if c < d {{ s = s + a }}', 's = s + xs[1] - b']
    out = []
    for f in range(functions):
        out += [f'fn f{f}(a: int, b: int, c: int, d: int, xs: List[int]) -> int {{', f'    var s = a + {f}']
        out += ['    ' + forms[(i + f) % len(forms)].format(k=i % 3) for i in range(lines)]
        out += ['    s', '}', '']
    out += ['fn main() {', '    let xs = [3, 1, 4]', '    var t = 0']
    out += [f'    t = t + f{f}({f}, 2, 3, 4, xs)' for f in range(functions)]
    out += ['    print("{t}")', '}']
    return '\n'.join(out) + '\n'


LOWER = lower_program()
# fenrir's own source copies a plain parameter at function entry only in these functions (FENRIR_ENTRY_REPORT=1 names
# them while the base copy is lowered). Each is a small or one-off value: a slice of the arguments, and lists handed
# to the `str_from_utf8` builtin. A new entry copy anywhere in fenrir's own source fails by name.
SELF_ENTRY_COPIES = ['command given', 'digits_text d', 'finish out']
# The native leg's sixth smoke lowers a larger program of the same form, 20 functions of 40 statements (9,364 lines of
# FIR), past the interpreter's budget: the self-compiled fenrir must verify it within the job's memory.
NATIVE_LOWER = lower_program(20, 40)


# The wide smoke types 40 functions of 40 statements. A call that lends the type checker `read` while a later argument
# of the same call writes it keeps a copy of the whole checker, whose tables grow with the program, so the charge grew
# with the square of the program: 775 MB here, and a native self-compiled fenrir ran out of 6 GB on its own source.
# Without such a call it is 117 MB.
WIDE = lower_program(40, 40)
WIDE_CHARGE = 200000000


def smoke_dir(probe, name):
    """Where a smoke runs: one with a program of its own in a directory of its own, since a module is its whole
    directory."""
    return probe / name if name in ('lower', 'wide') else probe


def write_programs(probe, lower):
    """The smokes' programs, each where `smoke_dir` says."""
    for name, text in (('probe.lu', PROGRAM), ('lower/fixture.lu', lower), ('wide/fixture.lu', WIDE)):
        (probe / name).parent.mkdir(parents=True, exist_ok=True)
        (probe / name).write_text(text)
# The native leg's bounds on fenrir's own unit report: 93 units of whole functions at the default target when
# measured (clef#39), the largest one function of about 19,300 lines.
UNITS_LOW, UNITS_HIGH, UNIT_CEILING, UNIT_TARGET = 80, 110, 20000, 10000


def host_builtins():
    """The core prelude's host builtins: `env_args` and every name declared after it."""
    text = (ROOT / 'src/resolve/resolve.lu').read_text()
    m = re.search(r'^fn core_prelude\(\) -> List\[str\] \{ \[(.*?)\] \}', text, re.S | re.M)
    names = re.findall(r'"(\w+)"', m.group(1))
    return names[names.index('env_args'):]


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


def stubbed_copy(dest, real=()):
    """Copy src/ to dest and add the stub files, stubbing every host name a module calls but those in `real`;
    answers {module: [names]}."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(ROOT / 'src', dest)
    host, sigs, added = host_builtins(), signatures(), {}
    for d in [dest] + sorted(p for p in dest.iterdir() if p.is_dir()):
        text = '\n'.join(f.read_text() for f in sorted(d.glob('*.lu')))
        names = sorted(n for n in host if n not in real and re.search(r'(?<![\w.])' + n + r'\(', text))
        if not names:
            continue
        lines = ['//! member: true', '', '// Census stubs: the host builtins this module calls, answering plain values.']
        for n in names:
            params, result = sigs[n]
            body = plain(result)
            if body is None:
                raise SystemExit(f'FAIL self-census no plain value for {n} -> {result}')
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


def smoke_list():
    """(name, the smoke's arguments) for each smoke but the file one."""
    return ([('version', ['--version'])] + [(view, [f'--emit={view}', 'probe.lu']) for view in ('tokens', 'ast', 'typed')]
            + [('lower', ['--emit=fir', 'fixture.lu']), ('wide', ['--emit=typed', 'fixture.lu'])])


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
    write_programs(probe, NATIVE_LOWER)
    env = {k: v for k, v in os.environ.items() if not k.startswith('FENRIR_UNIT_')}
    env['FENRIR_UNIT_REPORT'] = '1'
    smokes = smoke_list() + [('file', ['--emit=tokens', str(ROOT / CHECK_SOURCE)])]
    copy, built, failures = out / 'copy' / 'src', out / 'copy' / 'fenrir-native', 0
    stubs = stubbed_copy(copy, real=HOST_NATIVE)
    print(f'self-native copy: {len({n for v in stubs.values() for n in v})} host names stubbed, '
          f'{" ".join(HOST_NATIVE)} real', flush=True)
    if not checked(copy, 'native'):
        return 1
    code, secs, peak, err = measured([fenrir, 'build', 'main.lu', '-o', built], copy, env=env)
    (out / 'copy' / 'build.stderr').write_text(err)
    other = [line for line in err.splitlines() if not line.startswith('UNIT')]
    print(('PASS' if code == 0 else 'FAIL') + f' self-native-build exit={code} secs={secs:.0f} peak_mb={peak}'
          + ('' if code == 0 else f': {" | ".join(other[-3:])[:400]!r}'), flush=True)
    if code != 0:
        rows = ['self-native-units'] + [f'self-native-smoke-{name}' for name, _ in smokes]
        for row in rows:
            print(f'FAIL {row}: not run, the build failed', flush=True)
        print(f'self-native: {len(rows) + 1} failed', flush=True)
        return 1
    found, big = units_problems(err)
    print(('FAIL' if found else 'PASS') + ' self-native-units ' + (', '.join(found) if found else
          f'{err.count("UNIT ")} units, the largest {big[2]} lines (functions {big[0]}-{big[1]})'), flush=True)
    failures += bool(found)
    for name, args in smokes:
        t = time.time()
        r = subprocess.run([str(built), *args], cwd=smoke_dir(probe, name), capture_output=True, timeout=600)
        took = time.time() - t
        want = subprocess.run([str(fenrir), *args], cwd=smoke_dir(probe, name), capture_output=True, timeout=300)
        ok = want.returncode == 0 and (r.returncode, r.stdout, r.stderr) == (0, want.stdout, want.stderr)
        detail = f'({len(want.stdout.splitlines())} lines) secs={took:.1f}'
        if not ok:
            mine, theirs = r.stdout.decode(errors='replace').splitlines(), want.stdout.decode(errors='replace').splitlines()
            k = next((i for i in range(min(len(mine), len(theirs))) if mine[i] != theirs[i]), min(len(mine), len(theirs)))
            detail += (f': exit {r.returncode}, wanted {want.returncode}; first difference at line {k + 1}: '
                       f'native {mine[k] if k < len(mine) else None!r}, real {theirs[k] if k < len(theirs) else None!r}; '
                       f'native stderr {r.stderr[-200:]!r}')
        print(('PASS' if ok else 'FAIL') + f' self-native-smoke-{name} {detail}', flush=True)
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
    for module, names in stubbed_copy(base, real=HOST_NATIVE).items():
        print(f'self-census stubs {module}: {" ".join(names)}', flush=True)
    if not checked(base, 'base'):
        return 1
    fir_path = out / 'main.fir'
    for mode in ('typed', 'fir', 'asm'):
        argv, at = [fenrir, f'--emit={mode}', 'main.lu'], base if mode == 'asm' else ROOT / 'src'
        if mode != 'fir':
            code, secs, peak, err = measured(argv, at)
        else:
            with open(fir_path, 'wb') as fir:
                code, secs, peak, err = measured(argv, at, fir, dict(os.environ, FENRIR_ENTRY_REPORT='1'))
            found = sorted(line[len('ENTRY '):] for line in err.splitlines() if line.startswith('ENTRY '))
            err = '\n'.join(line for line in err.splitlines() if not line.startswith('ENTRY '))
            extra = [e for e in found if e not in SELF_ENTRY_COPIES]
            missing = [e for e in SELF_ENTRY_COPIES if e not in found]
            ok = code == 0 and not extra and not missing
            print(('PASS' if ok else 'FAIL') + f' self-census-entry-copies {len(found)}: {", ".join(found)}'
                  + ('' if ok else f'; unexpected {extra}, missing {missing}'), flush=True)
            failures += not ok
        ok = code == 0
        print(('PASS' if ok else 'FAIL') + f' self-census-{mode} exit={code} secs={secs:.2f} peak_mb={peak}'
              + ('' if ok else f': {err.strip()[:240]!r}'), flush=True)
        failures += not ok

    probe = out / 'probe'
    write_programs(probe, LOWER)
    if failures:
        print('self-census: smokes not run', flush=True)
        return 1
    source = ROOT / CHECK_SOURCE
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    pinned = digest == CHECK_SHA256
    print(('PASS' if pinned else 'FAIL') + f' self-census-source-pin {CHECK_SOURCE} sha256 {digest}'
          + ('' if pinned else f', pinned {CHECK_SHA256}: check the file smoke against the change, then pin the new digest'),
          flush=True)
    failures += not pinned
    (out / 'smoke').mkdir(exist_ok=True)
    built = [out / 'smoke' / name for name in ('probe-self', 'probe-real')]
    env = dict(os.environ, FENRIR_TOOLCHAIN=os.environ.get('FENRIR_TOOLCHAIN', str(ROOT / '.wolf-bin')))
    for name, args in smoke_list() + [('file', ['--emit=tokens', str(source)]), ('build', ['build', 'probe.lu', '-o'])]:
        report, costs = out / 'smoke' / f'{name}.outcome', out / 'smoke' / f'{name}.costs'
        mine, theirs = [[str(p)] if name == 'build' else [] for p in built]
        r = subprocess.run([str(fenrir), 'interpret', str(fir_path), '--steps', '400000000', '--bytes', str(SMOKE_BYTES),
                            '--report', str(report), '--costs', str(costs), '--', *args, *mine],
                           cwd=smoke_dir(probe, name), capture_output=True, timeout=600, env=env)
        want = subprocess.run([str(fenrir), *args, *theirs], cwd=smoke_dir(probe, name), capture_output=True,
                              timeout=300, env=env)
        outcome = report.read_text() if report.is_file() else None
        record = costs.read_text() if costs.is_file() else ''
        charged, stepped = re.search(r'^bytes (\d+)$', record, re.M), re.search(r'^steps (\d+)$', record, re.M)
        charge = int(charged[1]) if charged else -1
        steps = int(stepped[1]) if stepped else -1
        lower_pin = hashlib.sha256(LOWER.encode()).hexdigest()
        bounded = ((name != 'file' or 0 <= charge <= CHECK_CHARGE)
                   and (name != 'wide' or 0 <= charge <= WIDE_CHARGE)
                   and (name != 'lower' or (0 <= steps <= LOWER_STEPS and lower_pin == LOWER_SHA256)))
        ok = r.returncode == 0 and outcome == 'exit 0\n' and want.returncode == 0 and r.stdout == want.stdout and bounded
        if name == 'build':
            ok = ok and all(p.is_file() for p in built) and built[0].read_bytes() == built[1].read_bytes()
        detail = f' ({len(want.stdout.splitlines())} lines'
        if name == 'file':
            detail += f'; {steps} steps, charged {charge} of {SMOKE_BYTES} bytes, bound {CHECK_CHARGE}'
        if name == 'wide':
            detail += f'; charged {charge} of {SMOKE_BYTES} bytes, bound {WIDE_CHARGE}'
        if name == 'lower':
            detail += (f'; {steps} steps, bound {LOWER_STEPS}; charged {charge} of {SMOKE_BYTES} bytes; program sha256 '
                       f'{lower_pin}' + ('' if lower_pin == LOWER_SHA256 else f', pinned {LOWER_SHA256}'))
        detail += ')'
        print(('PASS' if ok else 'FAIL') + f' self-census-smoke-{name}{detail}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r} {r.stderr[:160]!r}, '
                               f'wanted {want.stdout[:120]!r}'), flush=True)
        failures += not ok
    print(f'self-census: {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
