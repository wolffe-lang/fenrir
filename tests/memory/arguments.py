#!/usr/bin/env python3
"""fenrir#44, stage 9: plain arguments pass without the deep copy ([mem.tier0.mode.read]).

A plain argument is read by the callee, "immutable for the whole call", so the caller passes it as it is; a callee
copies a `read` parameter once, at entry, only when it moves it out or stores it. Each row prints its answer on the
given engine; on the interpreter each `charge` row's `--costs` bytes must also be under its bound.
- `charge`: the answer both wolf 0.2.42 and lupin 0.1.63 give, and a bound on the interpreter's charged bytes.
- `escape`: a corpus program that returns or stores its `read` parameter. wolf refuses it (E1002, `[mem.tier0.mode.read]`);
  lupin runs it, and fenrir's answer is lupin's, a named difference that guards the callee's copy: wolf-interp#402
  for a returned or kept parameter (five rows), wolf-interp#404 for one stored into a `mut` parameter
  (`read-param-escape-mut`).
- `open`: a place passed `read` and written by a later argument of the same call. When its lend begins is
  wolf-lang#1275; until it is answered fenrir keeps the copy there and its answer, `2`. wolf prints `3` and lupin
  traps `exclusivity`; `--reference` records both, as the open question.
- `place`: which places keep that copy, by the path rule of one call's claims (src/types/claims.lu): a read of
  `xs[0]` beside a later `take` of `xs[1]` drops it (distinct elements); beside a later `take` of the same element,
  of a prefix (`xs`) or of an extension (`xs[1]` read as part of `xs`) it keeps it. Each row's twin is the same call
  with an empty list of the read argument's type in its place, whose copy costs almost nothing however arguments are
  lowered: on the interpreter a row that drops the copy charges within a tenth of a copy (13,000 bytes; one is about
  131,000) of its twin, and a row that keeps it more than half a copy (65,000 bytes) above it. `--reference`: both tools answer the
  distinct-element call; the three that keep it are moves of a lent place, which wolf refuses (E1001) and lupin traps
  (`exclusivity`), a named difference until moves are checked.

  arguments.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/memory'))
from let_cases import COST_CASES

CORPUS = ROOT / '.wolf-bin/reference'

# One program for the `place` rows: ten thousand ints in `xs[0]` (and in `ys`, so every variant allocates alike),
# differing only in the call.
PLACE = '''//! check: run(exit=0)
//! phase: run
fn keep(a: List[int], take b: List[int]) -> int {
    a.len + b.len
}

fn keep2(a: List[int], take b: List[List[int]]) -> int {
    a.len + b.len
}

fn keep3(a: List[List[int]], take b: List[int]) -> int {
    a.len + b.len
}

fn main() {
    var xs = List[List[int]]()
    (mut xs).push(List[int]())
    (mut xs).push([2, 3])
    var ys = List[int]()
    var i = 0
    while i < 10000 {
        (mut xs[0]).push(i % 7)
        (mut ys).push(i % 7)
        i += 1
    }
    var zs = [2, 3]
    var zz = [List[int](), [2, 3]]
    var ww = [[1]]
    let n = CALL
    print("{n}")
}
'''


def place(name, call, empty, answer, keeps):
    """A `place` row: the call, and its twin with `empty` (an empty list of its type) in place of the read argument."""
    head, rest = call.split('(', 1)
    twin = head + '(' + empty + ', ' + rest.split(', ', 1)[1]
    return (name, 'place', PLACE.replace('CALL', call), answer, dict(twin=PLACE.replace('CALL', twin), keeps=keeps))


# (name, kind, source or corpus path, answer, bound on the interpreter's charged bytes, or a `place` row's twin)
CASES = [
    ('passed-on-three-calls', 'charge',
     '//! check: run(exit=0)\n//! phase: run\nfn c3(xs: List[int], i: int) -> int {\n    xs[i]\n}\n\n'
     'fn c2(xs: List[int], i: int) -> int {\n    c3(xs, i)\n}\n\nfn c1(xs: List[int], i: int) -> int {\n'
     '    c2(xs, i)\n}\n\nfn main() {\n    var xs = List[int]()\n    var i = 0\n    while i < 1000 {\n'
     '        (mut xs).push(i % 7)\n        i += 1\n    }\n    var sum = 0\n    i = 0\n'
     '    while i < 1000 {\n        sum += c1(xs, i)\n        i += 1\n    }\n    print("{sum}")\n}\n',
     '2997\n', 65536),
    ('returned-copy', 'charge',
     '//! check: run(exit=0)\n//! phase: run\nfn dup(xs: List[int]) -> List[int] {\n    copy xs\n}\n\n'
     'fn main() {\n    var xs = List[int]()\n    var i = 0\n    while i < 1000 {\n'
     '        (mut xs).push(i % 7)\n        i += 1\n    }\n    var total = 0\n    i = 0\n'
     '    while i < 100 {\n        let ys = dup(xs)\n        total += ys.len\n        i += 1\n    }\n'
     '    print("{total}")\n}\n',
     '100000\n', 900000),
    ('stored-into-a-list', 'charge',
     '//! check: run(exit=0)\n//! phase: run\nfn keep(xs: List[int], mut out: List[List[int]]) {\n'
     '    (mut out).push(copy xs)\n}\n\nfn main() {\n    var xs = List[int]()\n    var i = 0\n'
     '    while i < 1000 {\n        (mut xs).push(i % 7)\n        i += 1\n    }\n'
     '    var out = List[List[int]]()\n    i = 0\n    while i < 100 {\n        keep(xs, mut out)\n'
     '        i += 1\n    }\n    print("{out.len} {out[99].len}")\n}\n',
     '100 1000\n', 900000),
    ('stored-into-a-mut-place', 'charge',
     '//! check: run(exit=0)\n//! phase: run\nstruct Box {\n    items: List[int],\n    n: int,\n}\n\n'
     'fn put(xs: List[int], mut b: Box) {\n    b.items = copy xs\n    b.n += 1\n}\n\nfn main() {\n'
     '    var xs = List[int]()\n    var i = 0\n    while i < 1000 {\n        (mut xs).push(i % 7)\n'
     '        i += 1\n    }\n    var b = Box { items: List[int](), n: 0 }\n    i = 0\n'
     '    while i < 100 {\n        put(xs, mut b)\n        i += 1\n    }\n'
     '    print("{b.n} {b.items.len}")\n}\n',
     '100 1000\n', 900000),
    ('byte-view-escape', 'escape', 'corpus/memory/byte_view_escape.lu', '4\n', None),
    ('nested-fn-read-param-return', 'escape', 'corpus/memory/nested_fn_read_param_return.lu', '1 2\n', None),
    ('read-param-escape-field', 'escape', 'corpus/memory/read_param_escape_field.lu', 'bx=4 xs=3\n', None),
    ('read-param-escape-local', 'escape', 'corpus/memory/read_param_escape_local.lu', 'ys=4 xs=3\n', None),
    ('read-param-escape-mut', 'escape', 'corpus/memory/read_param_escape_mut.lu', '', None),
    ('read-param-return', 'escape', 'corpus/memory/read_param_return.lu', 'ys=4 xs=3\n', None),
    ('read-then-later-write', 'open',
     '//! check: run(exit=0)\n//! phase: run\nfn f(a: List[int], k: int) -> int {\n    a.len + k\n}\n\n'
     'fn main() {\n    var g = [[1, 2], [3]]\n    print("{f(g[0], { (mut g[0]).push(5); 0 })}")\n}\n',
     '2\n', None),
    place('distinct-element-take', 'keep(xs[0], take xs[1])', 'List[int]()', '10002\n', keeps=False),
    place('same-element-take', 'keep(xs[0], take xs[0])', 'List[int]()', '20000\n', keeps=True),
    place('prefix-take', 'keep2(xs[0], take xs)', 'List[int]()', '10002\n', keeps=True),
    place('extension-take', 'keep3(xs, take xs[1])', 'List[List[int]]()', '4\n', keeps=True),
]
CASES += COST_CASES


def run(argv, cwd, timeout=600):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def source(kind, text):
    return (CORPUS / text).read_text() if kind == 'escape' else text


def tree(out, name, text):
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(text)
    return work


def reference(out):
    failures = 0
    for name, kind, text, answer, extra in CASES:
        work = tree(out / 'reference', name, source(kind, text))
        wolf = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        lupin = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(lupin.stdout)
        except (ValueError, TypeError):
            seen = {}
        said = seen.get('stdout_inline') or ''
        if kind in ('charge', 'copy-control'):
            ok = wolf.returncode == 0 and wolf.stdout.decode(errors='replace') == answer \
                and seen.get('verdict') == 'exit(0)' and said == answer
        elif kind == 'escape':
            ok = wolf.returncode != 0 and b'error[E1002]' in wolf.stderr and seen.get('verdict') == 'exit(0)' and said == answer
        elif kind == 'place' and extra['keeps']:
            ok = wolf.returncode != 0 and b'error[E1001]' in wolf.stderr and seen.get('verdict') == 'trap(exclusivity)'
        elif kind == 'place':
            ok = wolf.returncode == 0 and wolf.stdout.decode(errors='replace') == answer \
                and seen.get('verdict') == 'exit(0)' and said == answer
        else:
            ok = wolf.returncode == 0 and wolf.stdout == b'3\n' and seen.get('verdict') == 'trap(exclusivity)'
        print(('PASS' if ok else 'FAIL') + f' arguments-reference-{name}'
              + ('' if ok else f': wolf {wolf.returncode} {wolf.stdout[:60]!r} {wolf.stderr[:120]!r}; lupin {seen.get("verdict")} {said!r}'),
              flush=True)
        failures += not ok
    return failures


def interpret(compiler, work):
    """Lower and interpret one tree: (the run, its outcome, its charged bytes); None when fenrir refuses it."""
    fir = run([compiler, '--emit=fir', 'main.lu'], work)
    if fir.returncode != 0:
        return None, fir, -1
    (work / 'main.fir').write_bytes(fir.stdout)
    r = run([compiler, 'interpret', 'main.fir', '--steps', '100000000', '--bytes', str(1 << 30),
             '--report', 'outcome.txt', '--costs', 'costs.txt'], work)
    outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
    costs = (work / 'costs.txt').read_text() if (work / 'costs.txt').is_file() else ''
    m = re.search(r'^bytes (\d+)$', costs, re.M)
    return r, outcome, int(m.group(1)) if m else -1


def check(compiler, engine, out):
    failures = 0
    for name, kind, text, answer, bound in CASES:
        work = tree(out, name, source(kind, text))
        twin_charged = None
        if engine == 'interpreter':
            r, outcome, charged = interpret(compiler, work)
            if r is None:
                print(f'FAIL arguments-{name}-{engine} fenrir exit {outcome.returncode}: {outcome.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            if kind == 'place':
                tr, _, twin_charged = interpret(compiler, tree(out, name + '-twin', bound['twin']))
                if tr is None or tr.returncode != 0:
                    twin_charged = -1
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL arguments-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
            charged = None
        said = r.stdout.decode(errors='replace')
        ok = r.returncode == 0 and outcome == 'exit 0\n' and said == answer
        if kind == 'place':
            if twin_charged is None:
                within = True
            elif bound['keeps']:
                within = twin_charged >= 0 and 0 <= charged and charged - twin_charged > 65000
            else:
                within = twin_charged >= 0 and 0 <= charged and abs(charged - twin_charged) < 13000
            figure = '' if twin_charged is None else (f' charged {charged} bytes, its twin {twin_charged}: the copy '
                                                      + ('kept' if bound['keeps'] else 'dropped') + ' wanted')
        elif kind == 'copy-control':
            within = charged is None or charged > bound
            figure = '' if charged is None else f' charged {charged} bytes (must exceed {bound})'
        else:
            within = bound is None or charged is None or 0 <= charged < bound
            figure = '' if charged is None else f' charged {charged} bytes' + ('' if bound is None else f' (bound {bound})')
        print(('PASS' if ok and within else 'FAIL') + f' arguments-{name}-{engine}{figure}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {said[:80]!r}, wanted {answer!r}'), flush=True)
        failures += not (ok and within)
    print(f'arguments: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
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
