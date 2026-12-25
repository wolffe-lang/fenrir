#!/usr/bin/env python3
"""A bare tag raises wherever an expected row reaches it (`[gram.expr.tagident]`).

fenrir passed a function's or an annotation's row to an `if` branch and a block's tail, and stopped there. A `match`
arm's value (`0 => io`), a value assigned to a variable of a row type, and an inferred `!T` row through a branch or an
arm were E0301. Arms of different rows, or a plain arm beside a fallible one, were E0401. A tag that shares its name
with a function, a type or a prelude name was F0001 everywhere but in a `return` operand and a tail. Each row prints
what the program sees, with the answer wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both give, recorded
here and rechecked by `--reference`. wolf refuses the `REFUSED` programs too, and where it gives a code, its first error
has the same one at the same place: a tag the expected row lacks escapes (E0602, E0606) at the innermost value it comes
from, behind any branch, arm, block or group. lupin does not check rows ahead of a run.

  tag_positions.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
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
    ('tail-value',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => io,\n        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('tail-value-last',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        2 => n,\n        _ => io,\n    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('return-value',
     'fn second(n: int) -> int ! {io} {\n    return match n {\n        0 => io,\n        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('own-tag',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match first(n) {\n        eof => 0,\n        io => io,\n'
     '        v => v,\n    }\n}\n' + SHOW,
     '0 -1 2\n'),
    ('block-arm',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => { print("zero")\n io },\n'
     '        _ => n,\n    }\n}\n' + SHOW,
     'zero\n-1 1 2\n'),
    ('if-arm',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => if n == 0 { io } else { 4 },\n'
     '        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('nested-match',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => match n { 0 => io, _ => 4 },\n'
     '        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('payload-tag',
     'fn second(n: int) -> int ! {bad(int)} {\n    match n {\n        0 => bad(n + 1),\n        _ => n,\n'
     '    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('all-raise',
     'fn second(n: int) -> int ! {io, eof} {\n    match n {\n        0 => io,\n        _ => eof,\n    }\n}\n' + SHOW,
     '-1 -1 -1\n'),
    ('guard-value',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        k if k == 1 => io,\n        k => k,\n    }\n'
     '}\n' + SHOW,
     '0 -1 2\n'),
    ('enum-arms',
     'enum E { A, B }\nfn second(e: E) -> int ! {io} {\n    match e {\n        A => io,\n        B => 2,\n'
     '    }\n}\nfn main() { print("{second(E.A) else -1} {second(E.B) else -1}") }\n',
     '-1 2\n'),
    ('str-arms',
     'fn name(n: int) -> str ! {none_such} {\n    match n {\n        0 => none_such,\n        1 => "one",\n'
     '        _ => "many {n}",\n    }\n}\n'
     'fn main() { print("{name(0) else "-"} {name(1) else "-"} {name(5) else "-"}") }\n',
     '- one many 5\n'),
    ('list-arms',
     'fn build(n: int) -> List[int] ! {empty} {\n    match n {\n        0 => empty,\n'
     '        _ => [n, n + 1],\n    }\n}\nfn main() {\n    let a = build(0) else [9]\n'
     '    let b = build(3) else [9]\n    print("{a.len} {b[1]}")\n}\n',
     '1 4\n'),
    ('later-literal',
     'fn second(n: int) -> i64 ! {io} {\n    match n {\n        0 => 5,\n        1 => io,\n        _ => 6,\n'
     '    }\n}\n' + SHOW,
     '5 -1 6\n'),
    ('unit-ok',
     'fn check(n: int) -> () ! {io} {\n    match n {\n        0 => io,\n        _ => print("ok {n}"),\n'
     '    }\n}\nfn main() {\n    check(0) else |_| print("bad")\n    check(1) else |_| print("bad")\n}\n',
     'bad\nok 1\n'),
    ('match-let',
     'fn second(n: int) -> int ! {io} {\n    let r: int ! {io} = match n {\n        0 => io,\n'
     '        _ => n,\n    }\n    r else 8\n}\n' + SHOW,
     '8 1 2\n'),
    ('match-arg',
     'fn grab(r: int ! {io}) -> int { r else 9 }\nfn second(n: int) -> int ! {io} {\n    grab(match n {\n'
     '        0 => io,\n        _ => n,\n    })\n}\n' + SHOW,
     '9 1 2\n'),
    ('mixed-call',
     FIRST + 'fn second(n: int) -> int ! {io, eof} {\n    match n {\n        3 => first(n),\n        _ => n,\n'
     '    }\n}\n' + SHOW,
     '0 1 2\n'),
    ('mixed-call-first',
     FIRST + 'fn second(n: int) -> int ! {io, eof} {\n    match n {\n        3 => n,\n        _ => first(n),\n'
     '    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('narrow-call',
     'fn one(n: int) -> int ! {eof} { if n == 0 { eof } else { n } }\n'
     'fn second(n: int) -> int ! {io, eof} {\n    match n {\n        3 => one(n),\n        1 => io,\n'
     '        _ => n,\n    }\n}\n' + SHOW,
     '0 -1 2\n'),
    ('two-rows',
     'fn one(n: int) -> int ! {eof} { if n == 1 { eof } else { n } }\n'
     'fn two(n: int) -> int ! {io} { if n == 0 { io } else { n } }\nfn second(n: int) -> int ! {io, eof} {\n'
     '    match n {\n        1 => one(n),\n        _ => two(n),\n    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('open-row',
     'fn second(n: int) -> !int {\n    match n {\n        0 => Io,\n        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('open-row-if',
     'fn second(n: int) -> !int {\n    if n == 0 { Io } else { n }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('open-both',
     'fn second(n: int) -> !int {\n    match n {\n        0 => { if n == 0 { Io } else { 4 } },\n'
     '        1 => Eof,\n        _ => n,\n    }\n}\nfn main() {\n'
     '    let a = second(0) else |e| match e { Io => 7, Eof => 8 }\n'
     '    let b = second(1) else |e| match e { Io => 7, Eof => 8 }\n'
     '    print("{a} {b} {second(2) else -1}")\n}\n',
     '7 8 2\n'),
    ('open-return',
     'fn second(n: int) -> !int {\n    if n > 5 { return match n { 6 => Io, _ => 1 } }\n    n\n}\n'
     'fn main() { print("{second(6) else -1} {second(7) else -1} {second(2) else -1}") }\n',
     '-1 1 2\n'),
    ('store',
     'fn second(n: int) -> int ! {io} {\n    var r: int ! {io} = 3\n    r = io\n    r else 8\n}\n' + SHOW,
     '8 8 8\n'),
    ('store-if',
     'fn second(n: int) -> int ! {io} {\n    var r: int ! {io} = 3\n    r = if n == 0 { io } else { 4 }\n'
     '    r else 8\n}\n' + SHOW,
     '8 4 4\n'),
    ('store-item',
     'fn io() -> int { 5 }\nfn second(n: int) -> int ! {io} {\n    var r: int ! {io} = 3\n    r = io\n'
     '    r else 8\n}\n' + SHOW,
     '8 8 8\n'),
    ('item-arg',
     'fn io() -> int { 5 }\nfn grab(r: int ! {io}) -> int { r else 9 }\n'
     'fn second(n: int) -> int { grab(io) }\n' + PLAIN,
     '9 9 9\n'),
    ('item-let',
     'fn io() -> int { 5 }\nfn second(n: int) -> int ! {io} {\n    let r: int ! {io} = io\n    r else 8\n}\n' + SHOW,
     '8 8 8\n'),
    ('item-struct-arg',
     'struct io { a: int }\nfn grab(r: int ! {io}) -> int { r else 9 }\n'
     'fn second(n: int) -> int { grab(io) }\n' + PLAIN,
     '9 9 9\n'),
    ('prelude-arg',
     'fn grab(r: int ! {min}) -> int { r else 9 }\nfn second(n: int) -> int { grab(min) }\n' + PLAIN,
     '9 9 9\n'),
    ('item-if-branch',
     'fn io() -> int { 5 }\nfn second(n: int) -> int ! {io} {\n    if n == 0 { io } else { n }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('item-match-value',
     'fn io() -> int { 5 }\nfn second(n: int) -> int ! {io} {\n    match n {\n        0 => io,\n'
     '        _ => n,\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('if-two-rows',
     'fn one(n: int) -> int ! {io} { if n == 1 { io } else { n } }\n'
     'fn two(n: int) -> int ! {eof} { if n == 0 { eof } else { n } }\n'
     'fn second(n: int) -> int ! {io, eof} {\n    if n == 1 { one(n) } else { two(n) }\n}\n' + SHOW,
     '-1 -1 2\n'),
]
# lupin 0.1.63 stores or answers the function `io` in an `int ! {io}`; the clause and wolf raise the tag.
LUPIN_DIFFERS = {'store-item': 'io io io\n', 'item-if-branch': 'io 1 2\n', 'item-match-value': 'io 1 2\n'}

# (name, source, code, line:column).
REFUSED = [
    ('value-undeclared',
     FIRST + 'fn second(n: int) -> int ! {eof} {\n    match n {\n        0 => io,\n        _ => n,\n    }\n}\n' + SHOW,
     'E0301', '8:14'),
    ('value-wrong-type',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => io,\n        _ => "x",\n    }\n}\n' + SHOW,
     'E0401', '4:14'),
    ('wrong-first',
     'fn second(n: int) -> int ! {io} {\n    match n {\n        0 => "x",\n        _ => io,\n    }\n}\n' + SHOW,
     'E0401', '3:14'),
    ('escape-first',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match n {\n        3 => first(n),\n        _ => n,\n    }\n}\n' + SHOW,
     'E0602', '8:14'),
    ('escape-second',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match n {\n        3 => n,\n        _ => first(n),\n    }\n}\n' + SHOW,
     'E0602', '9:14'),
    ('escape-let',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let r: int ! {io} = match n {\n        3 => 1,\n'
     '        _ => first(n),\n    }\n    r else 8\n}\n' + SHOW,
     'E0602', '9:14'),
    ('escape-with-tag',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match n {\n        3 => io,\n        _ => first(n),\n    }\n}\n' + SHOW,
     'E0602', '9:14'),
    ('let-plain',
     'fn second(n: int) -> int ! {io} {\n    let r = match n { 0 => io, _ => 4 }\n    r\n}\n' + SHOW,
     'E0301', '2:28'),
    ('store-undeclared',
     'fn second(n: int) -> int ! {io} {\n    var r = 3\n    r = io\n    r\n}\n' + SHOW,
     'E0301', '3:9'),
    ('literal-field',
     'struct B { r: int ! {io} }\nfn second(n: int) -> int {\n    let b = B { r: io }\n    b.r else 8\n}\n' + PLAIN,
     'E0301', '3:20'),
    ('handler',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    first(n) else |e| match e {\n        eof => 0,\n'
     '        io => io,\n    }\n}\n' + SHOW,
     'E0301', '9:15'),
    ('handler-bare',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    first(n) else |_| io\n}\n' + SHOW,
     'E0301', '7:23'),
    ('item-plain',
     'fn io() -> int { 5 }\nfn second(n: int) -> int { let f = io\n n }\n' + PLAIN,
     'F0001', '2:36'),
    ('item-undeclared-arg',
     'fn io() -> int { 5 }\nfn grab(r: int ! {eof}) -> int { r else 9 }\n'
     'fn second(n: int) -> int { grab(io) }\n' + PLAIN,
     'F0001', '3:33'),
    ('escape-if-first',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { first(n) } else { n }\n}\n' + SHOW,
     'E0602', '7:17'),
    ('escape-if-second',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { n } else { first(n) }\n}\n' + SHOW,
     'E0602', '7:28'),
    ('escape-if-both',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { first(n) } else { first(n + 1) }\n}\n' + SHOW,
     'E0602', '7:17'),
    ('escape-if-tag-beside',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { io } else { first(n) }\n}\n' + SHOW,
     'E0602', '7:29'),
    ('escape-if-chain',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { n } else if n == 4 { first(n) } else { 7 }\n}\n' + SHOW,
     'E0602', '7:38'),
    ('escape-if-block',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    if n == 3 { n } else {\n        let m = n + 1\n'
     '        first(m)\n    }\n}\n' + SHOW,
     'E0602', '9:9'),
    ('escape-if-return',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    return if n == 3 { n } else { first(n) }\n}\n' + SHOW,
     'E0602', '7:35'),
    ('escape-if-let',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let r: int ! {io} = if n == 3 { n } else { first(n) }\n'
     '    r else 8\n}\n' + SHOW,
     'E0602', '7:48'),
    ('escape-if-arg',
     FIRST + 'fn grab(r: int ! {io}) -> int { r else 9 }\n'
     'fn second(n: int) -> int { grab(if n == 3 { n } else { first(n) }) }\n' + PLAIN,
     'E0602', '7:56'),
    ('escape-match-both',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match n {\n        3 => first(n),\n        _ => first(n + 1),\n'
     '    }\n}\n' + SHOW,
     'E0602', '8:14'),
    ('escape-match-if',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match n {\n        3 => n,\n'
     '        _ => if n == 4 { n } else { first(n) },\n    }\n}\n' + SHOW,
     'E0602', '9:37'),
    ('escape-block-tail',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    { first(n) }\n}\n' + SHOW,
     'E0602', '7:7'),
    ('escape-group',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    (first(n))\n}\n' + SHOW,
     'E0602', '7:6'),
    ('escape-let-plain',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let r: int ! {io} = first(n)\n    r else 8\n}\n' + SHOW,
     'E0602', '7:25'),
    ('escape-arg-plain',
     FIRST + 'fn grab(r: int ! {io}) -> int { r else 9 }\nfn second(n: int) -> int { grab(first(n)) }\n' + PLAIN,
     'E0602', '7:33'),
    ('store-escape',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    var r: int ! {io} = 3\n    r = first(n)\n    r else 8\n}\n' + SHOW,
     'E0602', '8:9'),
    ('escape-open-row',
     'fn g(n: int) -> int ! {eof, ..} { if n == 0 { eof } else { n } }\nfn second(n: int) -> int ! {io} {\n'
     '    if n == 3 { n } else { g(n) }\n}\n' + SHOW,
     'E0602', '3:28'),
    ('escape-if-payload',
     'fn g(n: int) -> int ! {bad(str)} { if n == 0 { bad("z") } else { n } }\n'
     'fn second(n: int) -> int ! {bad(int)} {\n    if n == 3 { n } else { g(n) }\n}\n' + SHOW,
     'E0606', '3:28'),
    ('escape-let-payload',
     'fn g(n: int) -> int ! {bad(str)} { if n == 0 { bad("z") } else { n } }\nfn second(n: int) -> int {\n'
     '    let r: int ! {bad(int)} = g(n)\n    r else 8\n}\n' + PLAIN,
     'E0606', '3:31'),
    ('escape-wrong-type',
     'fn g() -> str ! {eof} { eof }\nfn second(n: int) -> int ! {io} {\n    if n == 3 { n } else { g() }\n'
     '}\n' + SHOW,
     'E0401', '3:28'),
    ('escape-wrong-type-plain',
     'fn g() -> str ! {eof} { eof }\nfn second(n: int) -> int ! {io} { g() }\n' + SHOW,
     'E0401', '2:35'),
]
# wolf answers these two otherwise: E0401 for the first, and it runs the second.
WOLF_DIFFERS = {'item-undeclared-arg', 'item-plain'}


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
        lupin_ok = seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == LUPIN_DIFFERS.get(name, want)
        ok = wolf_ok and lupin_ok
        print(('PASS' if ok else 'FAIL') + f' tag-positions-reference-{name}'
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
        print(('PASS' if ok else 'FAIL') + f' tag-positions-reference-refused-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stderr[:200]!r}'), flush=True)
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
                print(f'FAIL tag-positions-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL tag-positions-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' tag-positions-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    for name, source, code, at in REFUSED:
        work = out / 'refused' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        r = run([compiler, '--emit=typed', 'main.lu'], work)
        seen = re.search(r'main\.lu:(\d+:\d+): error\[(\w+)\]', r.stderr.decode(errors='replace'))
        ok = r.returncode == (4 if code == 'F0001' else 2) and seen is not None and seen.groups() == (at, code)
        print(('PASS' if ok else 'FAIL') + f' tag-positions-refused-{name}'
              + ('' if ok else f': exit {r.returncode} {r.stderr[:160]!r}, wanted {code} at {at}'), flush=True)
        failures += not ok
    print(f'tag-positions: {len(CASES)} rows on the {engine} and {len(REFUSED)} refusals, {failures} failed', flush=True)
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
