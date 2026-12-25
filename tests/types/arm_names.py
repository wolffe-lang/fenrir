#!/usr/bin/env python3
"""fenrir#72: inside an arm, the name its pattern tests means what it means outside the `match`.

A bare pattern name that tests a tag or an enum case binds nothing, and every name in the arm resolves as it does
outside (`[gram.pat.nullary.scope]`): `io => { return io }` raises `io` where the function's row declares it
(`[gram.expr.tagident]`), over a function, type or prelude name of the same spelling too, and `io()` calls that
function. A `!T` function's row takes a capitalized tag raised there. fenrir refused each: E0301, F0001, or E0401 for
the call. A local of the name still wins, in the arm or around the `match`. Each row prints what the program sees, with
the answer wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both give, recorded here and rechecked by
`--reference`. `REFUSED` holds what stays refused, on fenrir alone: the tools refuse the first two with no code.

  arm_names.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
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
CAPS = ('fn first(n: int) -> int ! {Eof, Io} {\n    if n == 0 { return Eof }\n    if n == 1 { return Io }\n'
        '    n\n}\n')
SHOW = ('fn main() { print("{second(0) else -1} {second(1) else -1} {second(2) else -1}") }\n')

# (name, source, answer): both released tools give the answer.
CASES = [
    ('declared',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return io },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('match-over-a-result',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match first(n) {\n        eof => 0,\n'
     '        io => { return io },\n        v => v,\n    }\n}\n' + SHOW,
     '0 -1 2\n'),
    ('nested-arms',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => {\n'
     '            let w = first(n) else |g| match g { eof => { return 1 }, io => { return io } }\n'
     '            w\n        },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('branch-in-the-arm',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { if n > 0 { return io } else { 7 } },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('grouped',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return (io) },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('guarded-arm',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    match first(n) {\n        eof if n == 0 => { return io },\n'
     '        eof => 0,\n        io => { return io },\n        v => v,\n    }\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('argument',
     FIRST + 'fn grab(r: int ! {io}) -> int { r else 9 }\nfn second(n: int) -> int ! {io} {\n'
     '    let v = first(n) else |e| match e {\n        eof => { return 0 },\n'
     '        io => { return grab(io) },\n    }\n    v\n}\n' + SHOW,
     '0 9 2\n'),
    ('annotated-let',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { let r: int ! {io} = io\n return (r else 8) },\n    }\n'
     '    v\n}\n' + SHOW,
     '0 8 2\n'),
    ('raised-with-a-payload',
     'fn first(n: int) -> int ! {eof} {\n    if n == 0 { return eof }\n    n\n}\n'
     'fn second(n: int) -> int ! {eof(int)} {\n    first(n) else |e| match e {\n'
     '        eof => { return eof(3) },\n    }\n}\n' + SHOW,
     '-1 1 2\n'),
    ('enum-case',
     'enum E { Red, Blue }\nfn second(e: E) -> int ! {Red} {\n    match e {\n'
     '        Red => { return Red },\n        Blue => 2,\n    }\n}\n'
     'fn main() { print("{second(E.Red) else -1} {second(E.Blue) else -1}") }\n',
     '-1 2\n'),
    ('function-of-the-name',
     FIRST + 'fn io() -> int { 5 }\nfn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return io },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('struct-of-the-name',
     FIRST + 'struct io { a: int }\nfn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return io },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('prelude-name',
     'fn first(n: int) -> int ! {eof, min} {\n    if n == 0 { return eof }\n    if n == 1 { return min }\n'
     '    n\n}\nfn second(n: int) -> int ! {min} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        min => { return min },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('call-of-the-function',
     FIRST + 'fn io() -> int { 5 }\nfn second(n: int) -> int {\n    first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return io() },\n    }\n}\n'
     'fn main() { print("{second(0)} {second(1)} {second(2)}") }\n',
     '0 5 2\n'),
    ('local-wins',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let io = 4\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { return io },\n    }\n    v\n}\n' + SHOW,
     '0 4 2\n'),
    ('inner-let-wins',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { let io = 6\n return io },\n    }\n    v\n}\n' + SHOW,
     '0 6 2\n'),
    ('inferred-row',
     CAPS + 'fn second(n: int) -> !int {\n    let v = first(n) else |e| match e {\n        Eof => { return 0 },\n'
     '        Io => { return Io },\n    }\n    v\n}\n' + SHOW,
     '0 -1 2\n'),
    ('inferred-row-both',
     CAPS + 'fn second(n: int) -> !int {\n    let v = first(n) else |e| match e {\n        Eof => { return Io },\n'
     '        Io => { return Io },\n    }\n    v\n}\n' + SHOW,
     '-1 -1 2\n'),
    ('inferred-row-propagated',
     CAPS + 'fn second(n: int) -> !int {\n    let v = first(n) else |e| match e {\n        Eof => { return 0 },\n'
     '        Io => { return Io },\n    }\n    v\n}\nfn third(n: int) -> int ! {Io} { second(n)? + 1 }\n'
     'fn main() { print("{third(0) else -1} {third(1) else -1}") }\n',
     '1 -1\n'),
    ('inferred-row-handled',
     CAPS + 'fn second(n: int) -> !int {\n    let v = first(n) else |e| match e {\n        Eof => { return 0 },\n'
     '        Io => { return Io },\n    }\n    v\n}\nfn main() {\n'
     '    let r = second(1) else |e| match e { Io => 7 }\n    print("{r}")\n}\n',
     '7\n'),
    ('capitalized-binder',
     'fn second(n: int) -> !int {\n    match n { Xyz => { return Xyz } }\n}\n'
     'fn main() { print("{second(3) else -1}") }\n',
     '3\n'),
]
# lupin 0.1.63 answers the enum value from a function whose result is `int`; the clause and wolf raise the tag.
LUPIN_DIFFERS = {'enum-case': 'Red 2\n'}

# (name, source, code, line:column).
REFUSED = [
    ('tag-the-row-lacks',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return eof },\n        io => { return io },\n    }\n    v\n}\n' + SHOW,
     'E0301', '8:25'),
    ('tag-in-a-function-that-cannot-fail',
     FIRST + 'fn second(n: int) -> int {\n    first(n) else |e| match e {\n        eof => { return 0 },\n'
     '        io => { return io },\n    }\n}\nfn main() { print("{second(0)}") }\n',
     'E0301', '9:24'),
    ('tag-as-a-plain-value',
     FIRST + 'fn second(n: int) -> int ! {io} {\n    let v = first(n) else |e| match e {\n'
     '        eof => { return 0 },\n        io => { let x = io\n return 3 },\n    }\n    v\n}\n' + SHOW,
     'E0301', '9:25'),
    ('binder-spelled-as-a-raised-tag',
     CAPS + 'fn second(n: int) -> !int {\n    if n > 5 { return Io }\n    match n { Io => { return Io } }\n}\n' + SHOW,
     'F0001', '8:15'),
    ('outer-binder-spelled-as-a-raised-tag',
     CAPS + 'fn second(n: int) -> !int {\n    match n { Io => {\n        let v = first(n) else |e| match e {\n'
     '            Eof => { return 0 },\n            Io => { return Io },\n        }\n        return v\n    } }\n}\n' + SHOW,
     'F0001', '7:15'),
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
        lupin_ok = seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == LUPIN_DIFFERS.get(name, want)
        ok = wolf_ok and lupin_ok
        print(('PASS' if ok else 'FAIL') + f' arm-names-reference-{name}'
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
                print(f'FAIL arm-names-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL arm-names-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' arm-names-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    for name, source, code, at in REFUSED:
        work = out / 'refused' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        r = run([compiler, '--emit=typed', 'main.lu'], work)
        seen = re.search(r'main\.lu:(\d+:\d+): error\[(\w+)\]', r.stderr.decode(errors='replace'))
        ok = r.returncode == (4 if code == 'F0001' else 2) and seen is not None and seen.groups() == (at, code)
        print(('PASS' if ok else 'FAIL') + f' arm-names-refused-{name}'
              + ('' if ok else f': exit {r.returncode} {r.stderr[:160]!r}, wanted {code} at {at}'), flush=True)
        failures += not ok
    print(f'arm-names: {len(CASES)} rows on the {engine} and {len(REFUSED)} refusals, {failures} failed', flush=True)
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
