#!/usr/bin/env python3
"""fenrir#44, stage 6: a bare `return` in a function whose result is `()` with an error row.

`fn f() -> () ! {bad} { …; return }` leaves with the ok half of `() ! row`. fenrir typed it, then its lowering emitted
a `return` with no value for a function whose FIR result is the fallible pair, and the FIR verifier stopped it as an
internal error ("FIR_ARITY invalid return arity", or "FIR_ARITY struct fields" for coverage's shape, the `return`
inside a loop after a `?`). Four of fenrir's own functions have the shape. Each row prints what the program sees, with
the answer wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both give, recorded here and rechecked by
`--reference`.

  bare_return.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENTRY = '//! check: run(exit=0)\n//! phase: run\n'

# (name, source, answer): both released tools give the answer.
CASES = [
    ('bare-return-tag',
     ENTRY + 'fn check(n: int) -> () ! {bad} {\n    if n < 0 { return bad }\n    if n == 0 { return }\n'
     '    print("checked {n}")\n}\n\nfn main() {\n    check(0) else |_| print("bad")\n'
     '    check(2) else |_| print("bad")\n    check(-1) else |e| print("tag: {e}")\n}\n',
     'checked 2\ntag: bad\n'),
    ('bare-return-payload',
     ENTRY + 'fn check(n: int) -> () ! {Bad(str)} {\n    if n < 0 { return Bad("negative") }\n    if n == 0 { return }\n'
     '    print("checked {n}")\n}\n\nfn main() {\n    check(0) else |_| print("bad")\n'
     '    check(3) else |_| print("bad")\n    check(-1) else |_| print("bad")\n}\n',
     'checked 3\nbad\n'),
    ('bare-return-alias',
     ENTRY + 'error Failure = {Limit(str, int, int), Internal(str)}\n\nfn charge(n: int) -> () ! Failure {\n'
     '    if n > 3 { return Limit("cells", n, 3) }\n    if n < 0 { return Internal("negative") }\n'
     '    if n == 0 { return }\n    print("charged {n}")\n}\n\nfn main() {\n'
     '    charge(0) else |_| print("failed")\n    charge(2) else |_| print("failed")\n'
     '    charge(9) else |_| print("failed")\n}\n',
     'charged 2\nfailed\n'),
    ('bare-return-in-a-loop',
     ENTRY + 'error Failure = {Limit(str, int, int), Internal(str)}\n\n'
     'fn charge(mut used: List[int], n: int) -> () ! Failure {\n'
     '    if used[0] + n > 5 { return Limit("cells", used[0], n) }\n    used[0] += n\n}\n\n'
     'fn remember(mut used: List[int], key: int) -> () ! Failure {\n    var at = 0\n    while true {\n'
     '        charge(mut used, 1)?\n        if at == key { return }\n        at += 1\n    }\n}\n\nfn main() {\n'
     '    var used = [0]\n    remember(mut used, 2) else |_| print("over")\n    print("{used[0]}")\n'
     '    remember(mut used, 4) else |_| print("over")\n    print("{used[0]}")\n}\n',
     '3\nover\n5\n'),
    ('bare-return-after-unit-q',
     ENTRY + 'fn step(n: int) -> () ! {bad} {\n    if n < 0 { return bad }\n}\n\nfn walk(n: int) -> () ! {bad} {\n'
     '    step(n)?\n    if n == 0 { return }\n    step(n - 5)?\n    print("walked {n}")\n}\n\nfn main() {\n'
     '    walk(0) else |_| print("bad 0")\n    walk(7) else |_| print("bad 7")\n'
     '    walk(3) else |_| print("bad 3")\n}\n',
     'walked 7\nbad 3\n'),
]


def run(argv, cwd):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=300)


def reference(out):
    failures = 0
    for name, source, want in CASES:
        work = out / 'reference' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        wolf_ok = native.returncode == 0 and native.stdout.decode(errors='replace') == want
        lupin_ok = seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == want
        ok = wolf_ok and lupin_ok
        print(('PASS' if ok else 'FAIL') + f' bare-return-reference-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}'),
              flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, source, want in CASES:
        work = out / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        if engine == 'interpreter':
            fir = run([compiler, '--emit=fir', 'main.lu'], work)
            if fir.returncode != 0:
                print(f'FAIL bare-return-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL bare-return-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' bare-return-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    print(f'bare-return: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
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
