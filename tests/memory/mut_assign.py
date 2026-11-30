#!/usr/bin/env python3
"""fenrir#35, [mem.tier0.mode.mut]: a whole assignment to a `mut` parameter reaches the caller, whatever its type.

A `mut` parameter is value-result: the callee returns its final value and the call writes it back to the
argument's place. The checker drops the declaration of a bare arm name that settles as a nullary variant and
renumbers the declarations after it; the parameter modes published with them were not renumbered, so every `mut`
parameter declared after such a match lost its mode in the lowering, and its write-back with it. Each row assigns a
parameter whole (or a field holding an enum, whole) after such a match and prints what the caller sees, with the one
answer wolf 0.2.42 and lupin 0.1.63 give, recorded here and rechecked by `--reference`; `mut-before` is the control
that never lost its mode. The two `arm-*` rows assign inside a match arm on the same parameter: before fenrir#31 the
arm's binding shared the parameter's payload, so an in-place write there hid the lost assignment.

  mut_assign.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SIZE = 'fn size(e: E) -> int { match e { A(xs) => xs.len, B => 0 } }\n'
# A function whose match settles a bare arm name as a nullary variant (`Off`), declared before the `mut` function:
# the checker then drops that name's candidate declaration and renumbers the rest, which is what fenrir#35 is about.
NULLARY = 'enum Q { On, Off }\nfn on(q: Q) -> int { match q { On => 1, Off => 0 } }\n'

CASES = [
    ('enum-payload', 'enum E { A(List[int]), B }\n' + SIZE + 'fn grow(mut e: E) {\n    e = E.A([1, 2, 3])\n}\n'
     'fn main() {\n    var b = E.A([1])\n    grow(mut b)\n    print("{size(b)}")\n}\n', '3\n'),
    ('enum-no-payload', 'enum C { Red, Green }\n' + NULLARY + 'fn flip(mut c: C) {\n    c = C.Green\n}\n'
     'fn name(c: C) -> str { match c { Red => "red", Green => "green" } }\n'
     'fn main() {\n    var c = C.Red\n    flip(mut c)\n    print("{name(c)} {on(Q.On)}")\n}\n', 'green 1\n'),
    # wolf has no `Option` type (absence is the `none` row); this is the Option-shaped enum.
    ('option-shaped', 'enum N { Some(int), None }\n' + NULLARY + 'fn set(mut n: N) {\n    n = N.Some(7)\n}\n'
     'fn main() {\n    var n = N.None\n    set(mut n)\n    match n {\n        Some(k) => print("{k} {on(Q.On)}"),\n'
     '        None => print("none"),\n    }\n}\n', '7 1\n'),
    ('struct', 'struct P { x: int, items: List[int] }\n' + NULLARY + 'fn reset(mut p: P) {\n    p = P { x: 9, items: [4, 5] }\n}\n'
     'fn main() {\n    var p = P { x: 1, items: [1] }\n    reset(mut p)\n    print("{p.x} {p.items.len} {on(Q.Off)}")\n}\n',
     '9 2 0\n'),
    ('tuple', NULLARY + 'fn swap(mut t: (int, List[int])) {\n    t = (5, [1, 2])\n}\n'
     'fn main() {\n    var t = (1, [0])\n    swap(mut t)\n    print("{t.0} {t.1.len} {on(Q.On)}")\n}\n', '5 2 1\n'),
    ('enum-in-struct-field', 'enum E { A(List[int]), B }\n' + SIZE + 'struct H { e: E, n: int }\n'
     'fn fill(mut h: H) {\n    h.e = E.A([1, 2])\n}\nfn main() {\n    var h = H { e: E.B, n: 3 }\n    fill(mut h)\n'
     '    print("{size(h.e)} {h.n}")\n}\n', '2 3\n'),
    ('arm-assign', 'enum E { A(List[int]), B }\n' + SIZE + 'fn grow(mut e: E) {\n    match e {\n        A(xs) => {\n'
     '            let n = xs.len\n            e = E.A([1, 2, n])\n        },\n        B => { e = E.B }\n    }\n}\n'
     'fn main() {\n    var b = E.A([1])\n    grow(mut b)\n    print("{size(b)}")\n}\n', '3\n'),
    ('arm-move-assign', 'enum E { A(List[int]), B }\n' + SIZE + 'fn grow(mut e: E) {\n    match e {\n        A(xs) => {\n'
     '            var ys = copy xs\n            (mut ys).push(2)\n            e = E.A(move ys)\n        },\n        B => { e = E.B }\n'
     '    }\n}\nfn main() {\n    var b = E.A([1])\n    grow(mut b)\n    print("{size(b)}")\n}\n', '2\n'),
    # A `take` parameter after the dropped name keeps its mode too, and a `mut` one declared before it never lost it.
    ('take-after', 'enum E { A(List[int]), B }\n' + SIZE + 'fn keep(take xs: List[int]) -> int {\n    xs[0] = 5\n    xs[0]\n}\n'
     'fn main() {\n    var ys = [1]\n    print("{keep(take ys)} {size(E.B)}")\n}\n', '5 0\n'),
    ('mut-before', 'enum E { A(List[int]), B }\nfn grow(mut e: E) {\n    e = E.A([1, 2, 3])\n}\n' + SIZE
     + 'fn main() {\n    var b = E.A([1])\n    grow(mut b)\n    print("{size(b)}")\n}\n', '3\n'),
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
        ok = native.returncode == 0 and native.stdout.decode(errors='replace') == want \
            and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == want
        print(('PASS' if ok else 'FAIL') + f' mut-assign-reference-{name}'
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
                print(f'FAIL mut-assign-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL mut-assign-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' mut-assign-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    print(f'mut-assign: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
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
