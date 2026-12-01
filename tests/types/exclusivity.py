#!/usr/bin/env python3
"""fenrir#44, stage 8: the exclusivity of one call's claims ([mem.tier0.excl.1], [mem.tier0.excl.2], [mem.tier0.excl.4]).

Within one call, a `mut` claim (a `mut` argument, a receiver's `mut`, a `mut` in a nested call of a later argument) has
no other live path: a second claim whose place conflicts with it, or a non-`Copy` place lent `read` into the same call
that conflicts with it, is E1002 at the reference's site. Two places conflict when one path is a prefix of the other
([mem.model.path.disjoint]); index steps are one place unless [mem.model.place.elem] proves them distinct (two
different literals, an index against a member step, and for one call's claims R1's `i + k` offsets and R2's literal
induction). A `Copy` value read is never a lend.

Each `refuse` row is refused by wolf 0.2.42 with E1002 at its site, and lupin 0.1.63 traps `exclusivity`, except
`variable-element-one-place`: lupin runs it, which [mem.model.place.elem] item 2 permits ("the reference interpreter
... may run what the compiler refuses, never the reverse"). Each `run` row prints the answer both tools give, except
the two `Copy` reads before a claim (`string-read-mut`, `int-read-mut`): wolf runs them, as excl.4 and "A `str` is
`Copy`" ([mem.region.escape]) say, and lupin traps (wolffe-lang/wolf-interp#403). `--reference` rechecks every answer.

  exclusivity.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENTRY = '//! check: run(exit=0)\n//! phase: run\n'
TYPES = ('struct Inner {\n    items: List[int],\n    n: int,\n}\n\n'
         'struct Outer {\n    a: Inner,\n    b: Inner,\n    n: int,\n}\n\n'
         'struct Point {\n    x: int,\n    y: int,\n}\n\n')
SETUP = ('    var s = Outer { a: Inner { items: [1, 2], n: 0 }, b: Inner { items: [3], n: 0 }, n: 0 }\n'
         '    var g = [[1, 2], [3]]\n    var p = Point { x: 1, y: 2 }\n    var name = "ab"\n    var i = 0\n')
BAG = 'struct Bag {\n    items: List[int],\n    n: int,\n}\n\n'
LISTS = 'fn f(a: List[int], mut b: List[int]) -> int {\n    (mut b).push(9)\n    a.len\n}\n\n'


def call(fns, expression):
    """A program over the shared types and locals that prints one call's answer."""
    return ENTRY + TYPES + fns + 'fn main() {\n' + SETUP + '    print("{' + expression + '}")\n}\n'


def body(fns, lines):
    return ENTRY + TYPES + fns + 'fn main() {\n' + SETUP + lines + '}\n'


def bag(fn, setup, expression):
    return ENTRY + BAG + fn + 'fn main() {\n' + setup + '    print("{' + expression + '}")\n}\n'


BAG_SETUP = '    var s = Bag { items: [1, 2], n: 0 }\n'

# (name, kind, source, answer): `refuse` answers [line, column] of wolf's E1002; `run` answers stdout.
CASES = [
    ('same-binding', 'refuse',
     ENTRY + 'fn both(a: List[int], mut b: List[int]) -> int {\n    (mut b).push(9)\n    a.len\n}\n\n'
     'fn main() {\n    var xs = [1, 2]\n    print("{both(xs, mut xs)}")\n}\n', [10, 18]),
    ('field-read-whole-mut', 'refuse',
     bag('fn both(a: List[int], mut b: Bag) -> int {\n    (mut b.items).push(9)\n    a.len\n}\n\n', BAG_SETUP,
         'both(s.items, mut s)'), [15, 18]),
    ('whole-read-field-mut', 'refuse',
     bag('fn both(a: Bag, mut b: List[int]) -> int {\n    (mut b).push(9)\n    a.items.len\n}\n\n', BAG_SETUP,
         'both(s, mut s.items)'), [15, 18]),
    ('nested-read-over-mut', 'refuse',
     call('fn f(a: List[int], mut b: Inner) -> int {\n    (mut b.items).push(9)\n    a.len\n}\n\n', 'f(s.a.items, mut s.a)'),
     [30, 15]),
    ('nested-mut-under-read', 'refuse',
     call('fn f(a: Inner, mut b: List[int]) -> int {\n    (mut b).push(9)\n    a.items.len\n}\n\n', 'f(s.a, mut s.a.items)'),
     [30, 15]),
    ('element-read-list-mut', 'refuse',
     call('fn f(a: List[int], mut b: List[List[int]]) -> int {\n    (mut b).push([9])\n    a.len\n}\n\n', 'f(g[0], mut g)'),
     [30, 15]),
    ('list-read-element-mut', 'refuse',
     call('fn f(a: List[List[int]], mut b: List[int]) -> int {\n    (mut b).push(9)\n    a[0].len\n}\n\n', 'f(g, mut g[0])'),
     [30, 15]),
    ('mut-first-then-read', 'refuse',
     call('fn f(mut b: List[int], a: List[int]) -> int {\n    (mut b).push(9)\n    a.len\n}\n\n', 'f(mut g[0], g[0])'),
     [30, 25]),
    ('offset-same', 'refuse', call(LISTS, 'f(g[i + 1], mut g[i + 1])'), [30, 15]),
    ('copy-struct-read', 'refuse',
     call('fn f(a: Point, mut b: Point) -> int {\n    b.x = 7\n    a.x + b.x\n}\n\n', 'f(p, mut p)'), [30, 15]),
    ('mut-mut-prefix', 'refuse',
     call('fn f(mut a: Inner, mut b: List[int]) -> int {\n    (mut b).push(9)\n    a.items.len\n}\n\n',
          'f(mut s.a, mut s.a.items)'), [30, 28]),
    ('receiver-claim-element-arg', 'refuse', body('', '    (mut g).push(g[0])\n    print("{g.len}")\n'), [25, 18]),
    ('variable-element-one-place', 'refuse', call(LISTS, 'f(g[i], mut g[1])'), [30, 15]),
    ('sibling-fields', 'run',
     bag('fn both(a: List[int], mut b: int) -> int {\n    b += 1\n    a.len + b\n}\n\n', BAG_SETUP, 'both(s.items, mut s.n)'),
     '3\n'),
    ('nested-disjoint', 'run', call(LISTS, 'f(s.a.items, mut s.b.items)'), '2\n'),
    ('literal-elements-disjoint', 'run', call(LISTS, 'f(g[0], mut g[1])'), '2\n'),
    ('offset-distinct', 'run', call(LISTS, 'f(g[i], mut g[i + 1])'), '2\n'),
    ('induction-distinct', 'run',
     body(LISTS, '    var t = 0\n    for j in 1..2 {\n        t += f(g[0], mut g[j])\n    }\n    print("{t}")\n'), '2\n'),
    ('two-reads', 'run', call('fn f(a: List[int], b: List[int]) -> int {\n    a.len + b.len\n}\n\n', 'f(g[0], g[0])'), '4\n'),
    ('copy-read-after-mut', 'run',
     call('fn f(mut b: Inner, k: int) -> int {\n    b.n = 5\n    k + b.n\n}\n\n', 'f(mut s.a, s.a.n)'), '5\n'),
    ('header-read', 'run',
     call('fn f(mut b: List[int], k: int) -> int {\n    (mut b).push(9)\n    k + b.len\n}\n\n', 'f(mut g[0], g[0].len)'), '5\n'),
    ('read-whole-nested-call', 'run',
     call(LISTS + 'fn total(xs: List[List[int]]) -> int {\n    xs.len\n}\n\n', 'f(g[1], mut g[0]) + total(g)'), '3\n'),
    ('string-read-mut', 'run',
     call('fn f(a: str, mut b: str) -> int {\n    b = "xyz"\n    a.len\n}\n\n', 'f(name, mut name)'), '2\n'),
    ('int-read-mut', 'run',
     ENTRY + 'fn f(a: int, mut b: int) -> int {\n    b = 7\n    a\n}\n\n'
     'fn main() {\n    var n = 2\n    print("{f(n, mut n)}")\n    print("{n}")\n}\n', '2\n7\n'),
]

# lupin's answer where it is not the shared one: a run [mem.model.place.elem] item 2 permits, and wolf-interp#403.
LUPIN = {
    'variable-element-one-place': ('exit(0)', '2\n'),
    'string-read-mut': ('trap(exclusivity)', ''),
    'int-read-mut': ('trap(exclusivity)', ''),
}


def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def tree(out, name, source):
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(source)
    return work


def wolf_site(stderr):
    """wolf's first error, warnings skipped: [code, line, column] from its `-->` line."""
    text = stderr.decode(errors='replace')
    m = re.search(r'^error\[([EF]\d{4})\][^\n]*\n\s*-->\s*(?:\./)?main\.lu:(\d+):(\d+)', text, re.M)
    return [m.group(1), int(m.group(2)), int(m.group(3))] if m else None


def fenrir_site(stderr):
    """fenrir's first diagnostic in main.lu: [code, line, column]."""
    m = re.search(rb'^(?:\S*/)?main\.lu:(\d+):(\d+): error\[([EF]\d{4})\]', stderr, re.M)
    return [m.group(3).decode(), int(m.group(1)), int(m.group(2))] if m else None


def reference(out):
    failures = 0
    for name, kind, source, answer in CASES:
        work = tree(out / 'reference', name, source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        if kind == 'refuse':
            theirs = LUPIN.get(name, ('trap(exclusivity)', ''))
            ok = native.returncode != 0 and wolf_site(native.stderr) == ['E1002'] + answer
        else:
            theirs = LUPIN.get(name, ('exit(0)', answer))
            ok = native.returncode == 0 and native.stdout.decode(errors='replace') == answer
        ok = ok and seen.get('verdict') == theirs[0] and (seen.get('stdout_inline') or '') == theirs[1]
        print(('PASS' if ok else 'FAIL') + f' exclusivity-reference-{name}'
              + ('' if ok else f': wolf {native.returncode} {wolf_site(native.stderr)} {native.stdout[:60]!r}; '
                 f'lupin {seen.get("verdict")} {seen.get("stdout_inline")!r}'), flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, kind, source, answer in CASES:
        work = tree(out, name, source)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)
        if kind == 'refuse':
            got = fenrir_site(fir.stderr)
            ok = fir.returncode == 2 and got == ['E1002'] + answer and not fir.stdout
            print(('PASS' if ok else 'FAIL') + f' exclusivity-{name}-{engine} E1002 at {answer[0]}:{answer[1]}'
                  + ('' if ok else f': fenrir exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if fir.returncode != 0:
            print(f'FAIL exclusivity-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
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
                print(f'FAIL exclusivity-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == answer
        print(('PASS' if ok else 'FAIL') + f' exclusivity-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {answer!r}'), flush=True)
        failures += not ok
    print(f'exclusivity: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('mode', choices=('check',))
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--engine', choices=('interpreter', 'native'), required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--reference', action='store_true')
    a = p.parse_args()
    if a.engine == 'native':
        assert sys.platform == 'linux', 'native execution requires Linux, not a skip'
    out = a.out.resolve()
    failures = reference(out) if a.reference else 0
    failures += check(a.compiler.resolve(), a.engine, out)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
