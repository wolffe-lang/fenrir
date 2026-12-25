#!/usr/bin/env python3
"""The inferred row of a `!T` function holds every tag its returned values can carry.

fenrir computes the rows before it types any body. It read a call's tags only under `?`, and only for a plain name, so
a `!T` function that returned a fallible call, a variable or a parameter was E0602, and so was `module.f(x)?`. Each row
prints what the program sees, with the answer wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both give,
recorded here and rechecked by `--reference`. `handled`, `payload`, `list-index-match`, `var-row-unused` and
`binder-shadows` hold the row to no more than that: a wider one would need more arms, or a tag `main` does not list. wolf refuses
the `REFUSED` programs too, its first error the same at the same place, except `field`: the row of a value fenrir cannot
read before typing is refused by name.

  inferred_rows.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FIRST = ('fn first(n: int) -> int ! {eof, io} {\n    if n == 0 { return eof }\n    if n == 1 { return io }\n'
         '    n\n}\n')
SHOW = 'fn main() { print("{second(0) else -1} {second(1) else -1} {second(2) else -1}") }\n'
PLAIN = SHOW.replace(' else -1', '')

# (name, source, answer): both released tools give the answer.
CASES = [
    ('tail',
     FIRST + 'fn second(n: int) -> !int {\n    first(n)\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('return',
     FIRST + 'fn second(n: int) -> !int {\n    return first(n)\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('return-early',
     FIRST + 'fn second(n: int) -> !int {\n    if n < 2 { return first(n) }\n    n\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('group',
     FIRST + 'fn second(n: int) -> !int {\n    (first(n))\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('if',
     FIRST + 'fn second(n: int) -> !int {\n    if n == 3 { n } else { first(n) }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('match',
     FIRST + 'fn second(n: int) -> !int {\n    match n {\n        3 => n,\n        _ => first(n),\n    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('block',
     FIRST + 'fn second(n: int) -> !int {\n    let m = n\n    { first(m) }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('match-binder',
     FIRST + 'fn second(n: int) -> !int {\n    match n {\n        3 => 3,\n        k => first(k),\n    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('handled',
     FIRST + 'fn second(n: int) -> !int {\n    first(n)\n}\nfn main() {\n'
     '    let a = second(0) else |e| match e { eof => 7, io => 8 }\n'
     '    let b = second(1) else |e| match e { eof => 7, io => 8 }\n    print("{a} {b}")\n}\n',
     '7 8\n'),
    ('chain',
     FIRST + 'fn middle(n: int) -> !int { first(n) }\nfn second(n: int) -> !int {\n    middle(n)\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('chain-later',
     FIRST + 'fn second(n: int) -> !int {\n    middle(n)\n}\nfn middle(n: int) -> !int { first(n) }\n' + SHOW,
     '-1 -1 2\n'),
    ('mutual',
     'fn second(n: int) -> !int {\n    if n == 0 { Io } else { other(n - 1) }\n}\n'
     'fn other(n: int) -> !int { if n == 0 { Eof } else { second(n - 1) } }\n' + SHOW,
     '-1 -1 -1\n'),
    ('recursive-if',
     'fn second(n: int) -> !int {\n    if n == 0 { return Io }\n    if n == 1 { return 1 }\n'
     '    second(n - 2)\n}\n' + SHOW,
     '-1 1 -1\n'),
    ('two-callees',
     'fn one(n: int) -> int ! {eof} { if n == 0 { eof } else { n } }\n'
     'fn two(n: int) -> int ! {io} { if n == 1 { io } else { n } }\nfn second(n: int) -> !int {\n'
     '    if n == 0 { one(n) } else { two(n) }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('payload',
     'fn g(n: int) -> int ! {bad(int)} { if n == 0 { bad(4) } else { n } }\n'
     'fn second(n: int) -> !int { g(n) }\nfn main() {\n'
     '    let a = second(0) else |e| match e { bad(k) => k }\n    print("{a} {second(2) else -1}")\n}\n',
     '4 2\n'),
    ('unit',
     'fn g(n: int) -> () ! {eof} { if n == 0 { return eof } }\nfn second(n: int) -> !() { g(n) }\n'
     'fn main() {\n    second(0) else |_| print("e")\n    second(1) else |_| print("e")\n    print("done")\n'
     '}\n',
     'e\ndone\n'),
    ('open-row',
     FIRST + 'fn second(n: int) -> int ! {eof, ..} { first(n) }\n' + SHOW,
     '-1 -1 2\n'),
    ('list-get-if',
     'fn second(n: int) -> !int {\n    let xs = [4, 5]\n    if n == 9 { 1 } else { xs.get(n) }\n}\n' + SHOW,
     '4 5 -1\n'),
    ('to-int-if',
     'fn second(n: int) -> !int {\n    if n == 0 { "x".to_int() } else { "12".to_int() }\n}\n' + SHOW,
     '-1 12 12\n'),
    ('host-if',
     'fn second(n: int) -> !str {\n    if n == 0 { "a" } else { fs_read_text("no/such") }\n}\n'
     'fn main() { print("{second(0) else "-"} {second(1) else "-"}") }\n',
     'a -\n'),
    ('map-read',
     'fn second(n: int) -> !int {\n    var m = Map[int, int]()\n    m[1] = 5\n    m[n]\n}\n' + SHOW,
     '-1 5 -1\n'),
    ('map-param',
     'fn look(m: Map[int, int], n: int) -> !int { m[n] }\nfn second(n: int) -> int ! {none} {\n'
     '    var m = Map[int, int]()\n    m[1] = 5\n    look(m, n)?\n}\n' + SHOW,
     '-1 5 -1\n'),
    ('list-index-match',
     'fn second(n: int) -> !int {\n    let xs = [4, 5, 6]\n    xs[n]\n}\nfn main() -> int ! {oops} {\n'
     '    print("{second(1)?}")\n    0\n}\n',
     '5\n'),
    ('variable',
     FIRST + 'fn second(n: int) -> !int {\n    let r = first(n)\n    r\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-if',
     FIRST + 'fn second(n: int) -> !int {\n    let r = if n == 3 { 3 } else { 4 }\n    let q = first(n)\n'
     '    if n == 3 { r } else { q }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-chain',
     FIRST + 'fn second(n: int) -> !int {\n    let r = first(n)\n    let q = r\n    return q\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-annotated',
     FIRST + 'fn second(n: int) -> !int {\n    let r: int ! {eof, io} = first(n)\n    r\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-mutable',
     FIRST + 'fn second(n: int) -> !int {\n    var r: int ! {eof, io} = 3\n    r = first(n)\n    r\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-question',
     FIRST + 'fn second(n: int) -> !int {\n    let r = first(n)\n    r?\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('param',
     'fn second(r: int ! {io}) -> !int { r }\nfn main() { print("{second(3) else -1}") }\n',
     '3\n'),
    ('param-question',
     'fn second(r: int ! {io}) -> !int { r? }\nfn main() { print("{second(3) else -1}") }\n',
     '3\n'),
    ('param-raised',
     FIRST + 'fn relay(r: int ! {eof, io}) -> !int { r }\nfn second(n: int) -> int ! {eof, io} { relay(first(n)) }\n' + SHOW,
     '-1 -1 2\n'),
    ('group-question',
     FIRST + 'fn second(n: int) -> !int {\n    (first(n))?\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('if-question',
     FIRST + 'fn second(n: int) -> !int {\n    (if n == 3 { first(3) } else { first(n) })?\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('var-row-unused',
     FIRST + 'fn second(n: int) -> !int {\n    let r = first(n)\n    let q = r else 3\n    q\n}\n'
     'fn main() -> int ! {oops} {\n    print("{second(1)?}")\n    0\n}\n',
     '3\n'),
    ('binder-shadows',
     FIRST + 'fn second(n: int) -> !int {\n    let r = first(3)\n    let q = r else 4\n    match n + q { r => r }\n'
     '}\nfn main() -> int ! {oops} {\n    print("{second(3)?}")\n    0\n}\n',
     '6\n'),
    ('arm-discard',
     FIRST + 'fn second(n: int) -> !int {\n    if n == 5 { first(0) else 3 } else { n }\n}\n' + SHOW,
     '0 1 2\n'),
]
# The same through an imported function, written beside each program as geo/geo.lu.
GEO = 'pub ' + FIRST
CASES += [(name, 'use geo\n\nfn second(n: int) -> !int {\n' + body + '}\n' + SHOW, '-1 -1 2\n') for name, body in (
    ('imported-question', '    geo.first(n)?\n'),
    ('imported-tail', '    geo.first(n)\n'),
    ('imported-branch', '    return if n == 3 { n } else { geo.first(n) }\n'),
)]

# (name, source, code, line:column).
REFUSED = [
    ('escape-caller',
     FIRST + 'fn second(n: int) -> !int { first(n) }\nfn third(n: int) -> int ! {io} { second(n)? }\n' + SHOW,
     'E0602', '7:34'),
    ('open-caller',
     'fn g(n: int) -> int ! {eof, ..} { if n == 0 { eof } else { n } }\nfn second(n: int) -> !int { g(n) }\n' + SHOW,
     'E0602', '2:29'),
    ('wrong-type',
     'fn g() -> str ! {eof} { eof }\nfn second(n: int) -> !int { g() }\n' + SHOW,
     'E0401', '2:29'),
    ('unit-of-int',
     FIRST + 'fn second(n: int) -> !() { first(n) }\nfn main() {\n    second(0) else |_| print("e")\n'
     '    print("done")\n}\n',
     'E0401', '6:28'),
    ('field',
     'struct B { r: int ! {io} }\nfn second(b: B) -> !int { b.r }\nfn main() { print("x") }\n',
     'F0001', '2:27'),
]
WOLF_DIFFERS = {'field'}
LUPIN_DIFFERS = {}


def run(argv, cwd):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=300)


def reference(out):
    failures = 0
    for name, source, want in CASES:
        work = out / 'reference' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        if source.startswith('use geo'):
            (work / 'geo').mkdir(exist_ok=True)
            (work / 'geo/geo.lu').write_text(GEO)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        wolf_ok = native.returncode == 0 and native.stdout.decode(errors='replace') == want
        lupin_ok = seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == LUPIN_DIFFERS.get(name, want)
        ok = wolf_ok and lupin_ok
        print(('PASS' if ok else 'FAIL') + f' inferred-rows-reference-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}'),
              flush=True)
        failures += not ok
    for name, source, code, at in REFUSED:
        if name in WOLF_DIFFERS:
            continue
        work = out / 'reference-refused' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        first = re.search(r'^error\[(\w+)\][^\n]*\n\s*--> \S*?main\.lu:(\d+:\d+)', native.stderr.decode(errors='replace'), re.M)
        ok = native.returncode != 0 and (first is None or first.groups() == (code, at))
        print(('PASS' if ok else 'FAIL') + f' inferred-rows-reference-refused-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stderr[:200]!r}'), flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, source, want in CASES:
        work = out / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        if source.startswith('use geo'):
            (work / 'geo').mkdir(exist_ok=True)
            (work / 'geo/geo.lu').write_text(GEO)
        if engine == 'interpreter':
            fir = run([compiler, '--emit=fir', 'main.lu'], work)
            if fir.returncode != 0:
                print(f'FAIL inferred-rows-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL inferred-rows-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' inferred-rows-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    for name, source, code, at in REFUSED:
        work = out / 'refused' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        r = run([compiler, '--emit=typed', 'main.lu'], work)
        seen = re.search(r'main\.lu:(\d+:\d+): error\[(\w+)\]', r.stderr.decode(errors='replace'))
        ok = r.returncode == (4 if code == 'F0001' else 2) and seen is not None and seen.groups() == (at, code)
        print(('PASS' if ok else 'FAIL') + f' inferred-rows-refused-{name}'
              + ('' if ok else f': exit {r.returncode} {r.stderr[:160]!r}, wanted {code} at {at}'), flush=True)
        failures += not ok
    print(f'inferred-rows: {len(CASES)} rows on the {engine} and {len(REFUSED)} refusals, {failures} failed', flush=True)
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
