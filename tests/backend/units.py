#!/usr/bin/env python3
"""A program as several assembly units, built and run on Linux.

The pinned assembler refuses a source over 100,000 lines (clef#39), so `fenrir build` groups a long program's
functions into assembly units of whole functions, in order, a new unit begun when the next function would carry the
current one past a line target (10,000). A function longer than the target is a unit of its own, never split. Each
unit is assembled alone and one link takes them all. A program under the target is one unit, `--emit=asm` byte for
byte. `FENRIR_UNIT_LINES=N` sets the target; `FENRIR_UNIT_REPORT=1` writes the grouping to standard error:
`UNITS n`, then `UNIT k functions a-b lines L code C` for each unit, L its lines and C its functions' lines.

Each source below is built three ways: as it is (one unit, nothing printed), with the report alone, and with
`FENRIR_UNIT_LINES=1` and the report, one function a unit. Between them the sources use several functions, string
blobs shared between functions, `print`'s newline, the text-space leaf (`words()`, whose one caller is the shared
word-stepping function, never the first), and a trap that names its source file. Rows, for each source NAME:
- one-NAME: the report alone shows one unit holding every function, its lines those of `--emit=asm`, its code the
  sum of the functions' lines there (from each `.globl __fenrir_fN` through its `.size` line);
- split-NAME: at FENRIR_UNIT_LINES=1, `UNITS n` for the n functions of `--emit=asm`, unit k holding function k
  alone, its code that function's lines;
- same-NAME: the split program's exit, stdout and stderr equal the one-unit program's;
- staging-NAME: no staging directory left by the split build, and the plain build printed nothing.
And for the source `long`, whose one long function is far longer than the others:
- whole-function: at a target between the long function and the others, the grouping is exactly the rule's, read
  from `--emit=asm`'s function lines: the long function alone in its unit with all its lines, the others grouped
  whole; the program's exit, stdout and stderr equal the one-unit program's.

Prediction: before fenrir reads the knob, every one-, split- and whole-function row is red with no `UNITS` line,
and every same- and staging- row passes (each build is one unit). Afterwards all pass.

  units.py FENRIR --out DIR

Cost: 16 builds (three a source, and one more for `long`), each a link of at most six units under the 2 GiB
link cap; about two minutes on a Linux machine.
"""
import argparse
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys

LINK_ADDRESS_SPACE = 2 << 30
REPORT = re.compile(r'^UNIT (\d+) functions (\d+)-(\d+) lines (\d+) code (\d+)$', re.M)

SOURCES = {
    'calls': '''fn square(n: int) -> int {
    n * n
}

fn shout(n: int) {
    print("value {n}")
}

fn main() -> int {
    var total = 0
    for i in 0..5 { total += square(i) }
    shout(total)
    print("done")
    0
}
''',
    'shared-strings': '''fn greet(name: str) -> str {
    "hello, {name}!"
}

fn label(n: int) -> str {
    "hello, {n}!"
}

fn main() -> int {
    print(greet("wolf"))
    print(label(3))
    let pack = greet("pack")
    print("hello, {pack}")
    0
}
''',
    'words': '''fn count(s: str) -> int {
    var n = 0
    for w in s.words() { n += 1 }
    n
}

fn show(s: str) {
    for w in s.words() { print("[{w}]") }
}

fn main() -> int {
    let text = " the quick\\tbrown  fox \\u{3000}é "
    print("{count(text)}")
    show(text)
    0
}
''',
    'traps': '''fn pick(xs: List[int], i: int) -> int {
    xs[i]
}

fn main() -> int {
    let xs = [1, 2, 3]
    print("{pick(xs, 1)}")
    var i: int = 7
    print("{pick(xs, i)}")
    0
}
''',
    'long': 'fn first(n: int) -> int {\n    n + 1\n}\n\nfn long(n: int) -> int {\n    var t = n\n'
            + ''.join(f'    t = (t * {3 + k % 7} + {k}) % 1000003\n' for k in range(60))
            + '    t\n}\n\nfn second(n: int) -> int {\n    n - 1\n}\n\nfn third(n: int) -> int {\n    n * 2\n}\n\n'
            + 'fn main() -> int {\n    print("{third(second(long(first(1))))}")\n    0\n}\n',
}


def cap():
    resource.setrlimit(resource.RLIMIT_AS, (LINK_ADDRESS_SPACE, LINK_ADDRESS_SPACE))


def build(fenrir, source, output, **knobs):
    env = {k: v for k, v in os.environ.items() if not k.startswith('FENRIR_UNIT_')}
    env.update(knobs)
    return subprocess.run([str(fenrir), 'build', str(source), '-o', str(output)], capture_output=True,
                          env=env, timeout=300, preexec_fn=cap)


def function_lines(asm):
    """Each function's lines in `--emit=asm`, in order: its `.globl __fenrir_fN` line through its `.size` line."""
    lines = asm.splitlines()
    out = []
    while True:
        n = len(out)
        try:
            start = lines.index(f'.globl __fenrir_f{n}')
        except ValueError:
            return out
        end = lines.index(f'.size __fenrir_f{n}, .-__fenrir_f{n}', start)
        out.append(end - start + 1)


def grouping(lines, target):
    """The rule: whole functions in order, a unit extended while the next function keeps it within the target."""
    groups, first = [], 0
    while first < len(lines):
        last, total = first, lines[first]
        while last + 1 < len(lines) and total + lines[last + 1] <= target:
            last += 1
            total += lines[last]
        groups.append((first, last, total))
        first = last + 1
    return groups


def report(stderr):
    """(units, [(first, last, lines, code)]) from the report, or (None, []) when there is none."""
    text = stderr.decode(errors='replace')
    n = re.search(r'^UNITS (\d+)$', text, re.M)
    return (int(n[1]) if n else None), [tuple(int(g) for g in m.groups()[1:]) for m in REPORT.finditer(text)]


def ran(program):
    p = subprocess.run([str(program)], capture_output=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def verdict(name, ok, detail):
    print(('PASS' if ok else 'FAIL') + f' units-{name}: {detail}', flush=True)
    return not ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('fenrir', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args()
    fenrir, out = a.fenrir.resolve(), a.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    failures = 0
    for name, text in SOURCES.items():
        work = out / name
        work.mkdir(parents=True)
        source = work / f'{name}.lu'
        source.write_text(text)
        asm = subprocess.run([str(fenrir), '--emit=asm', str(source)], capture_output=True, timeout=120)
        lines = function_lines(asm.stdout.decode())
        if asm.returncode != 0 or not lines:
            failures += verdict(f'asm-{name}', False, f'--emit=asm exit {asm.returncode}, {len(lines)} functions')
            continue
        plain = build(fenrir, source, work / 'one')
        alone = build(fenrir, source, work / 'reported', FENRIR_UNIT_REPORT='1')
        split = build(fenrir, source, work / 'split', FENRIR_UNIT_LINES='1', FENRIR_UNIT_REPORT='1')
        if plain.returncode != 0:
            failures += verdict(f'build-{name}', False, f'one-unit build exit {plain.returncode}: '
                                f'{plain.stderr.decode(errors="replace")[-240:]!r}')
            continue
        count, units = report(alone.stderr)
        want = [(0, len(lines) - 1, asm.stdout.count(b'\n'), sum(lines))]
        failures += verdict(f'one-{name}', alone.returncode == 0 and count == 1 and units == want,
                            f'build exit {alone.returncode}, UNITS {count}, units {units}, expected {want}')
        count, units = report(split.stderr)
        expected = [(k, k, n) for k, n in enumerate(lines)]
        failures += verdict(f'split-{name}', split.returncode == 0 and count == len(lines)
                            and [(f, l, c) for f, l, _, c in units] == expected,
                            f'build exit {split.returncode}, UNITS {count} for {len(lines)} functions, '
                            f'units {[(f, l, c) for f, l, _, c in units]}')
        one = ran(work / 'one')
        many = ran(work / 'split') if split.returncode == 0 else None
        failures += verdict(f'same-{name}', many == one,
                            f'one unit exit {one[0]} stdout {one[1][:80]!r} stderr {one[2][:120]!r}; '
                            f'split {"not built" if many is None else (many[0], many[1][:80], many[2][:120])!r}')
        left = [p.name for p in work.iterdir() if p.name.endswith('.fenrir-build')]
        failures += verdict(f'staging-{name}', not left and plain.stderr == b'',
                            f'staging left {left}; plain build stderr {plain.stderr[:120]!r}')
        if name == 'long':
            big = max(lines)
            others = [n for n in lines if n != big]
            target = (big + max(others)) // 2
            groups = grouping(lines, target)
            shaped = lines.count(big) == 1 and max(others) <= target < big and lines.index(big) > 0 \
                and any(f < l for f, l, _ in groups)
            if not shaped:
                failures += verdict('whole-function', False, f'the source no longer has its shape: lines {lines}, '
                                    f'target {target}, groups {groups}')
                continue
            whole = build(fenrir, source, work / 'whole', FENRIR_UNIT_LINES=str(target), FENRIR_UNIT_REPORT='1')
            count, units = report(whole.stderr)
            got = [(f, l, c) for f, l, _, c in units]
            again = ran(work / 'whole') if whole.returncode == 0 else None
            failures += verdict('whole-function', whole.returncode == 0 and count == len(groups) and got == groups
                                and again == one,
                                f'target {target}, function lines {lines}: units {got}, expected {groups}; '
                                f'output {"same" if again == one else "DIFFERENT" if again else "not built"}')
    print(f'units: {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
