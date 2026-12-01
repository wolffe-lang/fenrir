#!/usr/bin/env python3
"""fenrir#38: a plain value assigned to a row-typed place converts, as it does in a declaration's initialiser.

`var r: int ! {none} = 7` types; so does `r = 7` afterwards, and the same assignment to a `mut` parameter of that
type: a plain `T` where `T ! row` is expected is that result's ok half (`[type.fn.ret]` states the conversion for a
fallible tail; the released checkers apply it to an assignment too). Each row prints what the program sees, with the
answer the released tools give, recorded here and rechecked by `--reference`.

The `param` row is held to lupin 0.1.63 alone. wolf 0.2.42's checker accepts it, then its compiler stops with "cannot
compile this yet — `mut` parameters of non-flat types" (exit 4), a stated conservatism limit, so there is no compiled
answer to hold fenrir to. Every other row is held to both wolf 0.2.42 (`wolf run`) and lupin.

  row_assign.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SHOW = '    print("{r else 0}")\n'

# (name, source, answer, references): references names the released tools that hold the answer.
CASES = [
    ('init', 'fn main() {\n    var r: int ! {none} = 7\n' + SHOW + '}\n', '7\n', ('wolf', 'lupin')),
    ('local', 'fn main() {\n    var r: int ! {none} = none\n    r = 7\n' + SHOW + '}\n', '7\n', ('wolf', 'lupin')),
    ('param', 'fn set(mut r: int ! {none}) {\n    r = 7\n}\nfn main() {\n    var r: int ! {none} = none\n'
     '    set(mut r)\n' + SHOW + '}\n', '7\n', ('lupin',)),
    ('str-local', 'fn main() {\n    var r: str ! {none} = none\n    r = "seven"\n    print("{r else "zero"}")\n}\n',
     'seven\n', ('wolf', 'lupin')),
]


def run(argv, cwd):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=300)


def reference(out):
    failures = 0
    for name, source, want, held in CASES:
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
        ok = (wolf_ok or 'wolf' not in held) and (lupin_ok or 'lupin' not in held)
        print(('PASS' if ok else 'FAIL') + f' row-assign-reference-{name}' + ('' if 'wolf' in held else ' (lupin only)')
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}'),
              flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, source, want, _ in CASES:
        work = out / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        if engine == 'interpreter':
            fir = run([compiler, '--emit=fir', 'main.lu'], work)
            if fir.returncode != 0:
                print(f'FAIL row-assign-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL row-assign-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' row-assign-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    print(f'row-assign: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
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
