#!/usr/bin/env python3
"""Several-file modules, stage 1: one directory, one module (`[gram.item.module]`, D32; `[conf.directive.standalone]`).

Every `.lu` file in the entry's directory that is not a standalone entry is a member of the entry's module. The
members share one namespace: an item declared in any file is in scope in every file, in any order, with no import.
A name declared twice across the module's files is E0302. A member's own errors are reported at its own file, line
and column.

The specification says only that a directory is a module (`[gram.item.module]`) and which files join it
(`[conf.directive.standalone]`). Its forward namespace `mod` has no chapter yet (wolf-lang#1262). So every row is
spec-silent for the order, scope and duplicate rules (`mod.dir`, `mod.forward`, `mod.dup`). Its oracle is the one
answer wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both give for the same directory, recorded here and
rechecked by `--reference`. A row where the two tools disagree is not a row.

Kinds:
- `run`: fenrir compiles the entry with its members and runs it on the engine; the output is the references'. The
  FIR's blob 0 names the entry, wherever it sorts among the module's files (fenrir's own facet).
- `refuse`: fenrir refuses with the code, in the file, at the line and column the references report. A duplicate
  across files also names the first declaration's file in fenrir's message (fenrir's own facet).

  modules.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENTRY = '//! check: run(exit=0)\n//! phase: run\n'

# (name, kind, files {name: text}; the entry is main.lu, answer: stdout for `run`, [file, code, line, column] for
# `refuse`)
CASES = [
    ('two-files', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    print("{helper()}")\n}\n',
        'helper.lu': 'fn helper() -> int {\n    42\n}\n',
    }, '42\n'),
    ('forward', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    print("{later() + twice(4)}")\n}\nfn twice(n: int) -> int {\n    n * 2\n}\n',
        'z_other.lu': 'fn later() -> int {\n    twice(3) + 1\n}\n',
    }, '15\n'),
    ('struct-in-member', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    let p = Point { x: 3, y: 4 }\n    print("{norm1(p)}")\n}\n',
        'point.lu': 'struct Point { x: int, y: int }\nfn norm1(p: Point) -> int {\n    p.x + p.y\n}\n',
    }, '7\n'),
    ('enum-in-member', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    let s = Shape.Square(3)\n    match s {\n        Square(n) => print("{n * n}"),\n'
                   '        Dot => print("0"),\n    }\n}\n',
        'shape.lu': 'enum Shape { Square(int), Dot }\n',
    }, '9\n'),
    ('three-files', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    print("{a(1)}")\n}\n',
        'a.lu': 'fn a(n: int) -> int {\n    b(n + 1) * 10\n}\n',
        'b.lu': 'fn b(n: int) -> int {\n    n + 5\n}\n',
    }, '70\n'),
    ('mut-across-files', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    var xs = [1, 2]\n    grow(mut xs)\n    print("{xs.len} {xs[2]}")\n}\n',
        'grow.lu': 'fn grow(mut xs: List[int]) {\n    (mut xs).push(9)\n}\n',
    }, '3 9\n'),
    ('member-beside-standalone', 'run', {
        'main.lu': ENTRY + 'fn main() {\n    print("{helper()}")\n}\n',
        'helper.lu': 'fn helper() -> int {\n    5\n}\n',
        'x_test.lu': 'fn main() {\n    print("test")\n}\n',
    }, '5\n'),
    ('dup-across-files', 'refuse', {
        'main.lu': ENTRY + 'fn helper() -> int {\n    1\n}\nfn main() {\n    print("{helper()}")\n}\n',
        'twice.lu': 'fn helper() -> int {\n    2\n}\n',
    }, None),
    ('dup-member-sorts-first', 'refuse', {
        'main.lu': ENTRY + 'fn helper() -> int {\n    1\n}\nfn main() {\n    print("{helper()}")\n}\n',
        'a_twice.lu': 'fn helper() -> int {\n    2\n}\n',
    }, None),
    ('member-main', 'refuse', {
        'main.lu': ENTRY + 'fn main() {\n    print("main")\n}\n',
        'other.lu': 'fn main() {\n    print("other")\n}\n',
    }, None),
    ('member-parse-error', 'refuse', {
        'main.lu': ENTRY + 'fn main() {\n    print("main")\n}\n',
        'mangled.lu': 'fn ok() -> int {\n    1\n}\nfn mangled( {{{ not wolf\n',
    }, None),
    ('member-type-error', 'refuse', {
        'main.lu': ENTRY + 'fn main() {\n    print("{helper()}")\n}\n',
        'helper.lu': 'fn helper() -> int {\n    let s: str = 5\n    1\n}\n',
    }, None),
]

# The answer both references give for each `refuse` row, [file, code, line, column], as measured. When a member sorts
# before `main.lu`, the duplicate is reported in `main.lu`: the files are taken in name order, and the later
# declaration is the duplicate.
REFUSALS = {
    'dup-across-files': ['twice.lu', 'E0302', 1, 4],
    'dup-member-sorts-first': ['main.lu', 'E0302', 3, 4],
    'member-main': ['other.lu', 'E0302', 1, 4],
    'member-parse-error': ['mangled.lu', 'E0202', 4, 11],
    'member-type-error': ['helper.lu', 'E0401', 2, 18],
}

# fenrir's own facet of a duplicate across files: its message names the file of the first declaration.
FIRST = {
    'dup-across-files': 'main.lu:3:4',
    'dup-member-sorts-first': 'a_twice.lu:1:4',
    'member-main': 'main.lu:3:4',
}


def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def tree(out, name, files):
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob('*.lu'):
        old.unlink()
    for file_name, text in files.items():
        (work / file_name).write_text(text)
    return work


SITE = re.compile(r'(?:-->\s*|^)(?:\./)?([\w.]+\.lu):(\d+):(\d+)', re.M)
CODE = re.compile(r'error\[([EF]\d{4})\]')


def wolf_site(stderr):
    """wolf's first diagnostic: [file, code, line, column]."""
    text = stderr.decode(errors='replace')
    code, site = CODE.search(text), SITE.search(text)
    return [site.group(1), code.group(1), int(site.group(2)), int(site.group(3))] if code and site else None


def fenrir_site(stderr):
    """fenrir's first diagnostic, `FILE:LINE:COLUMN: error[CODE]`, as [file, code, line, column]."""
    m = re.search(rb'(?:^|/)([\w.]+\.lu):(\d+):(\d+): error\[([EF]\d{4})\]', stderr, re.M)
    return [m.group(1).decode(), m.group(4).decode(), int(m.group(2)), int(m.group(3))] if m else None


def reference(out):
    failures = 0
    for name, kind, files, answer in CASES:
        work = tree(out / 'reference', name, files)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        if kind == 'run':
            ok = native.returncode == 0 and native.stdout.decode(errors='replace') == answer \
                and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == answer
            detail = f'wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:200]!r}; lupin {seen!r}'
        else:
            want = REFUSALS.get(name)
            got = wolf_site(native.stderr)
            ok = native.returncode != 0 and got is not None and got == want \
                and seen.get('verdict') == f'fail({got[1]})'
            detail = f'wolf {got} (recorded {want}); lupin {seen.get("verdict")} {seen.get("diagnostics")!r:.300}'
        print(('PASS' if ok else 'FAIL') + f' modules-reference-{name}' + ('' if ok else ': ' + detail), flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, kind, files, answer in CASES:
        work = tree(out, name, files)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)
        if kind == 'refuse':
            want = REFUSALS.get(name)
            got = fenrir_site(fir.stderr)
            ok = fir.returncode != 0 and got == want
            if name in FIRST:
                ok = ok and f'the first declaration is at {FIRST[name]}'.encode() in fir.stderr
            print(('PASS' if ok else 'FAIL') + f' modules-{name}-{engine} {want}'
                  + ('' if ok else f': exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if fir.returncode != 0:
            print(f'FAIL modules-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
            failures += 1
            continue
        # fenrir's own facet: the module is named for its entry, wherever the entry sorts (blob 0 of the FIR).
        blobs = [(bytes.fromhex(line[5:]) if line[5:] != '-' else b'').decode(errors='replace')
                 for line in fir.stdout.decode(errors='replace').splitlines() if line.startswith('blob ')]
        if blobs[:1] != ['main.lu']:
            print(f'FAIL modules-{name}-{engine} FIR blob 0 is {blobs[:1]}, not the entry main.lu', flush=True)
            failures += 1
            continue
        if engine == 'interpreter':
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '1000000', '--bytes', str(16 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL modules-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == answer
        print(('PASS' if ok else 'FAIL') + f' modules-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {answer!r}'), flush=True)
        failures += not ok
    print(f'modules: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('mode', choices=('check',))
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--engine', choices=('interpreter', 'native'), required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--reference', action='store_true')
    a = p.parse_args()
    out = a.out.resolve()
    failures = reference(out) if a.reference else 0
    failures += check(a.compiler.resolve(), a.engine, out)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
