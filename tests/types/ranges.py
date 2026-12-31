#!/usr/bin/env python3
"""Ranges in `for` headers and in patterns: a header's literals, a loop to its type's last value, and `char` ranges.

`[type.range.value]` says a header never builds a range value, so `a..=b` computes no `b + 1`: a loop whose end is the
greatest value of its type runs that value and stops. fenrir added one to the end where the loop starts and trapped
`overflow` there, whatever the type. A header is no binding either, so its literals take the type the loop's body
gives them (`[type.numlit.default]`: `i32` only when nothing decides); fenrir held them to `i32` as if a `let` bound
them (fenrir#41). The rule that proves `xs[i]` and `xs[0]` two places added one to the literal end as well, so fenrir
itself trapped on such a loop.

A range pattern's ends are two literals of one type, integers or `char`s, and a `char` range tests by scalar value
(`[gram.pat.range]`, `[type.char.order]`). fenrir refused every `char` range (E0808, fenrir#40).

Each row prints what wolf 0.2.42 (`wolf run`) and lupin 0.1.63 (`conform-run`) both print, recorded here and rechecked
by `--reference`. wolf refuses each `REFUSED` program with the same code at the same place, but for
`WOLF_DIFFERS`; lupin does not type a literal ahead of a run. The `WORK` row holds the cost: an inclusive loop takes no more interpreter steps for each
pass than the exclusive loop over the same values.

  ranges.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
MAX = '9223372036854775807'
LEND = 'fn add(mut a: List[int], b: List[int]) { (mut a).push(b.len) }\n'


def body(lines, before=''):
    return before + 'fn main() {\n' + ''.join('    ' + line + '\n' for line in lines) + '}\n'


def count(setup, header, inside='n += 1'):
    """A program that prints how often the loop's body ran."""
    return body([*setup, 'var n: int = 0', 'for x in ' + header + ' { ' + inside + ' }', 'print("{n}")'])


def kind(arms, *values):
    """A program that prints the arm each `char` takes: 1 for the first, 0 for the `_` arm."""
    listed = ''.join(f'        {arm} => {i + 1},\n' for i, arm in enumerate(arms))
    return ('fn kind(c: char) -> int {\n    match c {\n' + listed + '        _ => 0,\n    }\n}\n'
            'fn main() {\n' + ''.join(f"    print(\"{{kind('{v}')}}\")\n" for v in values) + '}\n')


def taken(*arms):
    return ''.join(f'{arm}\n' for arm in arms)


def matched(pattern, ty, rest=True):
    return (f'fn f(v: {ty}) -> int {{\n    match v {{\n        {pattern} => 1,\n' + ('        _ => 0,\n' if rest else '')
            + '    }\n}\nfn main() { print("x") }\n')


# (name, source, answer): both released tools give the answer.
CASES = [
    # The last value of the type is a value of the loop.
    ('last-int', count([f'let hi: int = {MAX}'], 'hi - 2..=hi'), '3\n'),
    ('last-i32', count(['let hi: i32 = 2147483647'], 'hi - 2..=hi'), '3\n'),
    ('last-u8', count(['let hi: u8 = 255'], '0..=hi'), '256\n'),
    ('last-i8', count(['let lo: i8 = -128', 'let hi: i8 = 127'], 'lo..=hi'), '256\n'),
    ('last-u64', count(['let hi: u64 = 18446744073709551615'], 'hi - 1..=hi'), '2\n'),
    ('last-only', count([f'let hi: int = {MAX}'], 'hi..=hi'), '1\n'),
    ('last-continue', count([f'let hi: int = {MAX}'], 'hi - 3..=hi',
                            'n += 1\n        if x >= hi - 1 { continue }\n        n += 10'), '24\n'),
    ('last-break', count([f'let hi: int = {MAX}'], 'hi - 3..=hi',
                         'if x == hi { break }\n        n += 1'), '3\n'),
    ('last-nested', count(['let hi: u8 = 255'], '254..=hi', 'for y in 253..=hi { n += 1 }'), '6\n'),
    ('last-defer', body(['let hi: u8 = 255', 'for x in 254..=hi {', '    defer { print("d{x}") }',
                         '    print("b{x}")', '}']), 'b254\nd254\nb255\nd255\n'),
    ('last-return', 'fn first() -> int {\n    for x in 0..=' + MAX + ' { return x }\n    7\n}\n'
     'fn main() { print("{first()}") }\n', '0\n'),
    # What an inclusive loop did before stays.
    ('one', count([], '5..=5'), '1\n'),
    ('empty', count([], '5..=4'), '0\n'),
    ('empty-first-value', count([f'let lo: int = -{MAX} - 1'], '0..=lo'), '0\n'),
    ('first-value', count([f'let lo: int = -{MAX} - 1'], 'lo..=lo'), '1\n'),
    ('exclusive-last', count([f'let hi: int = {MAX}'], 'hi - 2..hi'), '2\n'),
    ('end-once', body(['var n: int = 0', 'var hi: int = 3', 'for x in 1..=hi {', '    hi = 9', '    n += 1', '}',
                       'print("{n} {hi}")']), '3 9\n'),
    ('end-order', body(['for x in f(1)..=f(2) { print("{x}") }'], 'fn f(n: int) -> int {\n    print("f{n}")\n    n\n}\n'),
     'f1\nf2\n1\n2\n'),
    ('row-inside', 'fn g(n: int) -> int ! {bad} {\n    if n == 3 { return bad }\n    n\n}\n'
     'fn f(k: int) -> int ! {bad} {\n    var t: int = 0\n    for i in 1..=k { t += g(i)? }\n    t\n}\n'
     'fn main() { print("{f(2) else -1} {f(3) else -1}") }\n', '3 -1\n'),
    # A header's literals take the type its body gives them.
    ('type-passed', body(['for x in 0..3000000000 {', '    let y: int = x', '    print("{y}")', '    break', '}']), '0\n'),
    ('type-u64', body(['for x in 0..=18446744073709551615 {', '    let y: u64 = x', '    print("{y}")', '    break', '}']),
     '0\n'),
    ('type-assigned', body(['var n: int = 7', 'for x in 0..=3000000000 {', '    n = x', '    break', '}',
                            'print("{n}")']), '0\n'),
    ('type-compared', body(['let n: int = 5', 'for x in 0..=3000000000 {', '    if x > n { print("{x}")', '        break }',
                            '}']), '6\n'),
    ('type-small', body(['for x in 0..=2 {', '    let y: u8 = x', '    print("{y}")', '}']), '0\n1\n2\n'),
    ('type-i32', body(['for x in 0..=2 { f(x) }'], 'fn f(n: i32) { print("{n}") }\n'), '0\n1\n2\n'),
    ('literal-last', body(['var n: int = 0', f'for a in 0..=1 {{ for x in 9223372036854775805..={MAX} {{ if x > n {{ n += 1 }} }} }}',
                           'print("{n}")']), '6\n'),
    # `xs[i]` with `i` from 1 up is never `xs[0]`, wherever the literal end lies.
    ('places-last', body(['var xs = [[1], [2], [3]]', f'for i in 1..={MAX} {{', '    add(mut xs[i], xs[0])',
                          '    if i == 2 { break }', '}', 'print("{xs[1].len} {xs[2].len}")'], LEND), '2 2\n'),
    ('places-small', body(['var xs = [[1], [2], [3]]', 'for i in 1..=2 { add(mut xs[i], xs[0]) }',
                           'print("{xs[1].len} {xs[2].len}")'], LEND), '2 2\n'),
    # A `char` range pattern tests by scalar value: each row asks at both ends and one past them.
    ('char-inclusive', kind(["'a'..='z'", "'A'..='Z'"], '`', 'a', 'z', '{', '@', 'A', 'Z', '['), taken(0, 1, 1, 0, 0, 2, 2, 0)),
    ('char-exclusive', kind(["'a'..'d'"], '`', 'a', 'c', 'd'), taken(0, 1, 1, 0)),
    ('char-one-value', kind(["'a'..='a'", "'b'..'c'"], 'a', 'b', 'c'), taken(1, 2, 0)),
    ('char-wide', kind([r"'\u{e0}'..='\u{ff}'", r"'\u{4e00}'..='\u{9fff}'", r"'\u{1f600}'..='\u{1f64f}'"],
                       r'\u{e9}', r'\u{4e2d}', r'\u{1f600}', r'\u{1f650}', 'a'), taken(1, 2, 3, 0, 0)),
    ('char-escape', kind([r"'\n'..='\r'"], r'\t', r'\n', r'\r', ' '), taken(0, 1, 1, 0)),
    ('char-across-surrogates', kind([r"'\u{d7ff}'..='\u{e000}'"], r'\u{d7fe}', r'\u{d7ff}', r'\u{e000}', r'\u{e001}'),
     taken(0, 1, 1, 0)),
    ('char-every-value', kind([r"'\u{0}'..='\u{10ffff}'"], r'\u{0}', r'\u{10ffff}'), taken(1, 1)),
    ('char-alternatives', kind(["'a'..='c' | 'x' | '0'..'2'"], 'b', 'x', '1', '2'), taken(1, 1, 1, 0)),
    ('char-literal-before', kind(["'m'", "'a'..='z'"], 'm', 'n', 'M'), taken(1, 2, 0)),
    ('char-guard', kind(["'a'..='z' if c != 'q'", "'q'"], 'p', 'q', 'Q'), taken(1, 2, 0)),
    ('char-bound', """fn f(c: char) -> str {
    match c {
        x @ 'a'..='z' => "{x}!",
        x => "{x}?",
    }
}
fn main() { print("{f('b')} {f('B')}") }
""", 'b! B?\n'),
    ('char-payload', """enum T { C(char), N }
fn f(t: T) -> int {
    match t {
        C('a'..='z') => 1,
        C(_) => 2,
        N => 3,
    }
}
fn main() { print("{f(T.C('k'))} {f(T.C('K'))} {f(T.N)}") }
""", '1 2 3\n'),
    ('char-tuple', """fn f(a: char, b: char) -> int {
    match (a, b) {
        ('a'..='c', '0'..='9') => 1,
        ('a'..='c', _) => 2,
        _ => 3,
    }
}
fn main() { print("{f('a', '5')} {f('b', 'x')} {f('x', '5')}") }
""", '1 2 3\n'),
    ('char-field', """struct P { c: char, n: int }
fn f(p: P) -> int {
    match p {
        P { c: 'a'..='c', n } => n,
        _ => 0,
    }
}
fn main() { print("{f(P { c: 'b', n: 4 })} {f(P { c: 'z', n: 4 })}") }
""", '4 0\n'),
    ('char-of-text', r"""fn main() {
    var t = ""
    for c in "aZ5\u{e9}".chars() {
        t = t + match c {
            'a'..='z' => "l",
            '0'..='9' => "d",
            _ => "o",
        }
    }
    print(t)
}
""", 'lodo\n'),
]

# (name, source, code, position): wolf's code and place.
REFUSED = [
    ('undecided', body(['for x in 0..3000000000 {', '    print("{x}")', '    break', '}']), 'E0415', '2:17'),
    ('decided-i32', body(['for x in 0..3000000000 {', '    let y: i32 = x', '    print("{y}")', '    break', '}']),
     'E0415', '2:17'),
    ('decided-u8', body(['for x in 0..=256 {', '    let y: u8 = x', '    print("{y}")', '    break', '}']), 'E0415', '2:18'),
    ('past-every-type', body(['for x in 0..=18446744073709551616 {', '    let y: u64 = x', '    print("{y}")', '    break',
                              '}']), 'E0415', '2:18'),
    ('binding-still-i32', body(['let hi = 3000000000', 'for x in 0..hi {', '    let y: int = x', '    print("{y}")',
                                '    break', '}']), 'E0415', '2:14'),
    ('places-end-inside', body(['var xs = [[1], [2], [3]]', 'for i in 1..=2 { add(mut xs[i], xs[2]) }',
                                'print("{xs[1].len}")'], LEND), 'E1002', '4:37'),
    ('places-last-inside', body(['var xs = [[1], [2], [3]]', f'for i in 1..={MAX} {{ add(mut xs[i], xs[2]) }}',
                                 'print("{xs[1].len}")'], LEND), 'E1002', '4:55'),
    # The ends of a range pattern have the matched value's type, checked from the first end to the second.
    ('char-end-on-char', matched("0..'z'", 'char'), 'E0401', '3:9'),
    ('char-end-on-int', matched("0..'z'", 'int'), 'E0401', '3:12'),
    ('char-start-int-end', matched("'a'..100", 'char'), 'E0401', '3:14'),
    ('char-start-int-end-below', matched("'a'..9", 'char'), 'E0401', '3:14'),
    ('char-on-int', matched("'a'..='z'", 'int'), 'E0401', '3:9'),
    ('char-on-byte', matched("'a'..='z'", 'byte'), 'E0401', '3:9'),
    ('char-start-str-end', matched("'a'..\"c\"", 'char'), 'E0808', '3:14'),
    ('char-start-bool-end', matched("'a'..true", 'char'), 'E0808', '3:14'),
    ('str-start-char-end', matched("\"a\"..'c'", 'char'), 'E0808', '3:9'),
    ('float-ends', matched('0.0..1.0', 'f64'), 'E0808', '3:9'),
    ('char-empty', matched("'a'..'a'", 'char'), 'E0815', '3:9'),
    ('char-reversed', matched("'z'..='a'", 'char'), 'E0815', '3:9'),
    ('char-no-rest', matched("'a'..='z'", 'char', rest=False), 'E0801', '2:5'),
    ('char-every-value-no-rest', matched(r"'\u{0}'..='\u{10ffff}'", 'char', rest=False), 'E0801', '2:5'),
]
# `[gram.pat.range]`: "Mixed endpoint types (`0..'z'`) are E0401 at the second endpoint". wolf says so of `'a'..100`, but
# reads `'a'..9` as an empty range (E0815) before it types the second end.
WOLF_DIFFERS = {'char-start-int-end-below'}

# (name, inclusive header, exclusive header) over a count `k` known only when it runs.
WORK = [('steps-each-pass', '1..=k', '0..k')]


def run(argv, cwd):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=300)


def program(work, source):
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(source)


def report(ok, name, why):
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else ': ' + why), flush=True)
    return not ok


def reference(out):
    failures = 0
    for name, source, want in CASES:
        work = out / 'reference' / name
        program(work, source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        ok = (native.returncode == 0 and native.stdout.decode(errors='replace') == want
              and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == want)
        failures += report(ok, f'ranges-reference-{name}',
                           f'wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}')
    for name, source, code, at in REFUSED:
        if name in WOLF_DIFFERS:
            continue
        work = out / 'reference-refused' / name
        program(work, source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        first = re.search(r'^error\[(\w+)\][^\n]*\n\s*--> \S*?main\.lu:(\d+:\d+)', native.stderr.decode(errors='replace'), re.M)
        ok = native.returncode != 0 and first is not None and first.groups() == (code, at)
        failures += report(ok, f'ranges-reference-refused-{name}', f'wolf {native.returncode} {native.stderr[:200]!r}')
    return failures


def interpret(compiler, work):
    """The program's exit, its outcome record, its output and the interpreter's steps."""
    fir = run([compiler, '--emit=fir', 'main.lu'], work)
    if fir.returncode != 0:
        return fir.returncode, f'fenrir: {fir.stderr[:240]!r}', '', -1
    (work / 'main.fir').write_bytes(fir.stdout)
    r = run([compiler, 'interpret', 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
             '--report', 'outcome.txt', '--costs', 'costs.txt'], work)
    outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else ''
    costs = (work / 'costs.txt').read_text() if (work / 'costs.txt').is_file() else ''
    steps = re.search(r'^steps (\d+)$', costs, re.M)
    return r.returncode, outcome, r.stdout.decode(errors='replace'), int(steps[1]) if steps else -1


def native(compiler, work):
    built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
    if built.returncode != 0:
        return built.returncode, f'build: {built.stderr[:240]!r}', '', -1
    r = run([work / 'program'], work)
    return r.returncode, f'exit {r.returncode}\n', r.stdout.decode(errors='replace'), -1


def each_pass(compiler, work, header):
    """Interpreter steps for one more pass of the loop, from 10 passes and from 1000."""
    steps = []
    for k in (10, 1000):
        program(work / str(k), body([f'let k: int = {k}', 'var n: int = 0', f'for x in {header} {{ n += x }}', 'print("{n}")']))
        steps.append(interpret(compiler, work / str(k))[3])
    return (steps[1] - steps[0]) / 990 if min(steps) > 0 else -1


def check(compiler, engine, out):
    failures = 0
    for name, source, want in CASES:
        work = out / name
        program(work, source)
        code, outcome, seen, _ = (interpret if engine == 'interpreter' else native)(compiler, work)
        failures += report(code == 0 and outcome == 'exit 0\n' and seen == want, f'ranges-{name}-{engine}',
                           f'exit {code} {outcome!r} {seen[:120]!r}, wanted {want!r}')
    for name, source, code, at in REFUSED:
        work = out / 'refused' / name
        program(work, source)
        r = run([compiler, '--emit=typed', 'main.lu'], work)
        seen = re.search(r'main\.lu:(\d+:\d+): error\[(\w+)\]', r.stderr.decode(errors='replace'))
        failures += report(r.returncode == 2 and seen is not None and seen.groups() == (at, code), f'ranges-refused-{name}',
                           f'exit {r.returncode} {r.stderr[:160]!r}, wanted {code} at {at}')
    if engine == 'interpreter':
        for name, inclusive, exclusive in WORK:
            mine, bound = each_pass(compiler, out / name / 'inclusive', inclusive), each_pass(compiler, out / name / 'exclusive', exclusive)
            print(f'INFO ranges-{name} inclusive {mine} exclusive {bound}', flush=True)
            failures += report(0 < mine <= bound, f'ranges-{name}', f'{mine} steps for each pass, the exclusive loop takes {bound}')
    print(f'ranges: {len(CASES)} rows on the {engine} and {len(REFUSED)} refusals, {failures} failed', flush=True)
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
