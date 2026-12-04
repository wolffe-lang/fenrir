#!/usr/bin/env python3
"""fenrir#31: a `for` binding, a match arm binding and a `get`/`first`/`last` answer hold their own value.

The settled rule is `[gram.pat.let]` (a pattern binding "holds its own value, moved or copied out of what was
matched, never a place in it"), `[mem.list.pop]` (a hit on an element that reaches heap storage is copied out whole;
`str` and flat elements allocate nothing) and wolf-lang#1169: an element store through such a binding is legal and
writes only the copy, and a loop that only reads its binding costs nothing new. fenrir decides it with one lowering
predicate, `reads_only`, so both engines run the same FIR.

Each row is a program with the one answer both released tools give, recorded here and rechecked by `--reference`
(wolf 0.2.42 native, lupin 0.1.63). Kinds:

- `store`: a use that is not a read. Read as a read, the walked value would change, so the printed answer is the
  proof. The FIR may change.
- `read`: a use in one of the predicate's read positions. The answer is checked, and the FIR must equal what the
  compiler before the change wrote (`own-values-seal.json`): a read position misread as a non-read adds a copy there.
  Positions 6-8 (`copy`, `push`, a list literal) are reads only because the destination copies; their answers fail
  if it does not.
- `unknown`: a use form the predicate has no rule for. It must copy: the FIR differs from the seal, the answer holds.
- `refuse`: fenrir refuses with the code at the line and column, as the reference does.

Two cost rows run on the interpreter only, from its logical byte ledger (the least `--bytes` a program exits under):
32 more rows walked by a loop that only reads cost what 32 more rows built and never walked cost, and walked by a
loop that stores through its binding they cost 32 copies of one row more, a copy measured by an explicit `copy`.

`check` runs one engine: `interpreter` (FIR through the bounded interpreter) or `native` (a linked program). Both
engines must give every row's answer; a row where they differ is a stop, never an expectation.

A later stage that moves a sealed read row on purpose never edits that seal. It commits its own dated record before
its source change, captured with the compiler at its base: the row's FIR digest there, its opcode counts there, and
the change it predicts in them. The row then passes only if the record starts from this seal (the base digest equals
the sealed one), the FIR differs from the base, and the opcode counts are exactly the base counts with the predicted
change, so the change undone or another instruction added in its place is red. Stage 9 (plain arguments passed as
they are) is `own-values-stage9-seal.json`: `read-argument` loses the caller copy of `total(row)`, one `call`, and
nothing else.

  own_values.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
  own_values.py seal --compiler FENRIR --out own-values-seal.json   (the compiler before the change)
  own_values.py seal-later --compiler BASE --out RECORD.json --row NAME --change OP=DELTA... --scope TEXT
  own_values.py selftest
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/memory'))
sys.path.insert(0, str(ROOT / 'tests/backend'))
from let_cases import READ_CASES, read_twins
from own_value_delta import calls_by_function

SEAL = ROOT / 'tests/memory/own-values-seal.json'
LATER = [ROOT / 'tests/memory/own-values-stage9-seal.json']  # later stages' records, oldest first

ROWS2 = '    let rows = [[1, 2], [3, 4]]\n'
SHOW2 = '    print("{rows[0][0]} {rows[1][0]}")\n    0\n}\n'

# (name, kind, source, answer[, extra]): answer is stdout for store/read/unknown, [code, line, column] for refuse
# and scope. extra: `reference`, the references' stdout for a row fenrir refuses by scope; `lupin`, a recorded
# lupin answer where lupin does not enforce the clause wolf and the specification do.
CASES = [
    # ---- stores and escapes through a `for` binding (wolf-lang#1169's two tables) ----
    ('for-store', 'store', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        row[0] = 0\n    }\n' + SHOW2,
     '1 3\n'),
    ('for-store-nested', 'store', 'fn main() -> int {\n    let cube = [[[1, 2]], [[5, 6]]]\n    for plane in cube {\n'
     '        plane[0][0] = 0\n    }\n    print("{cube[0][0][0]} {cube[1][0][0]}")\n    0\n}\n', '1 5\n'),
    ('for-store-map', 'store', 'fn main() -> int {\n    var a = Map[str, int]()\n    a["k"] = 1\n    var b = Map[str, int]()\n'
     '    b["k"] = 2\n    let maps = [a, b]\n    for m in maps {\n        m["k"] = 9\n    }\n'
     '    print("{maps[0]["k"] else 0} {maps[1]["k"] else 0}")\n    0\n}\n', '1 2\n'),
    ('for-store-field', 'store', 'struct Row { items: List[int] }\nfn main() -> int {\n'
     '    let rows = [Row { items: [1, 2] }, Row { items: [3, 4] }]\n    for r in rows {\n        r.items[0] = 0\n    }\n'
     '    print("{rows[0].items[0]} {rows[1].items[0]}")\n    0\n}\n', '1 3\n'),
    ('for-store-tuple', 'store', 'fn main() -> int {\n    let pairs = [([1, 2], 7), ([3, 4], 8)]\n    for (xs, n) in pairs {\n'
     '        xs[0] = n\n    }\n    let (a, _) = pairs[0]\n    print("{a[0]}")\n    0\n}\n', '1\n'),
    # a `for` over a `read` parameter: both references accept the store and print 1 (it writes the binding's copy).
    ('for-store-read-param', 'store', 'fn g(rows: List[List[int]]) -> int {\n    for row in rows {\n        row[0] = 0\n    }\n'
     '    rows[0][0]\n}\nfn main() -> int {\n    print("{g([[1, 2], [3, 4]])}")\n    0\n}\n', '1\n'),
    ('for-let-move', 'store', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        let r = row\n        r[0] = 0\n    }\n'
     + SHOW2, '1 3\n'),
    ('for-var-lend', 'store', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        var r = row\n        (mut r).push(9)\n'
     '    }\n    print("{rows[0].len} {rows[1].len}")\n    0\n}\n', '2 2\n'),
    ('for-lend-binding', 'store', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        (mut row).push(9)\n    }\n'
     '    print("{rows[0].len} {rows[1].len}")\n    0\n}\n', '2 2\n'),
    ('for-struct-init', 'store', 'struct W { items: List[int] }\nfn main() -> int {\n' + ROWS2 + '    for row in rows {\n'
     '        let w = W { items: row }\n        w.items[0] = 0\n    }\n' + SHOW2, '1 3\n'),
    ('for-nested-let', 'store', 'fn main() -> int {\n    let cube = [[[1, 2]], [[5, 6]]]\n    for plane in cube {\n'
     '        let line = plane[0]\n        line[0] = 0\n    }\n    print("{cube[0][0][0]} {cube[1][0][0]}")\n    0\n}\n', '1 5\n'),
    ('for-take', 'store', 'fn zap(take xs: List[int]) -> int {\n    xs[0] = 0\n    0\n}\nfn main() -> int {\n' + ROWS2
     + '    for row in rows {\n        let _ = zap(take row)\n    }\n' + SHOW2, '1 3\n'),
    ('for-last-assign', 'store', 'fn main() -> int {\n' + ROWS2 + '    var last = [0]\n    for row in rows {\n        last = row\n'
     '    }\n    last[0] = 0\n' + SHOW2, '1 3\n'),
    ('for-return', 'store', 'fn first(rows: List[List[int]]) -> List[int] {\n    for r in rows {\n        return r\n    }\n'
     '    [0]\n}\nfn main() -> int {\n' + ROWS2 + '    let f = first(rows)\n    f[0] = 0\n' + SHOW2, '1 3\n'),
    # aliasing through a call. fenrir has no modules (`use` is F0001, outside its scope), so each callee is a
    # separate function defined after its caller. A `take` hands the binding to a callee that stores through it.
    ('for-call-take', 'store', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        let _ = zap(take row)\n    }\n'
     + SHOW2 + 'fn zap(take xs: List[int]) -> int {\n    xs[0] = 0\n    0\n}\n', '1 3\n'),
    # A `mut` lend of a loop binding to a call is outside fenrir's scope (F0001), so the predicate never meets it;
    # the references answer `1 3`. Lifting the refusal must make this a `store` row.
    ('for-call-mut', 'scope', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        poke(mut row)\n    }\n' + SHOW2
     + 'fn poke(mut xs: List[int]) {\n    xs[0] = 0\n}\n', ['F0001', 4, 18], dict(reference='1 3\n')),
    # nested bindings: an inner `for` over a field of the outer binding, storing through the inner binding.
    ('for-nested-field-store', 'store', 'struct G { lists: List[List[int]] }\nfn main() -> int {\n'
     '    let gs = [G { lists: [[1, 2], [3]] }, G { lists: [[5]] }]\n    for g in gs {\n        for xs in g.lists {\n'
     '            xs[0] = 0\n        }\n    }\n    print("{gs[0].lists[0][0]} {gs[0].lists[1][0]} {gs[1].lists[0][0]}")\n'
     '    0\n}\n', '1 3 5\n'),
    # ---- match arm bindings ----
    ('arm-in-for-store', 'store', 'enum Box { Full(List[int]), Empty }\nfn main() -> int {\n'
     '    let boxes = [Box.Full([1, 2]), Box.Empty]\n    for b in boxes {\n        match b {\n'
     '            Full(xs) => { xs[0] = 0 },\n            Empty => {},\n        }\n    }\n    match boxes[0] {\n'
     '        Full(xs) => print("{xs[0]}"),\n        Empty => print("empty"),\n    }\n    0\n}\n', '1\n'),
    ('arm-take', 'store', 'enum Box { Full(List[int]), Empty }\nfn zap(take xs: List[int]) -> int {\n    xs[0] = 0\n    0\n}\n'
     'fn main() -> int {\n    let boxes = [Box.Full([1, 2]), Box.Empty]\n    for b in boxes {\n        match b {\n'
     '            Full(xs) => { let _ = zap(take xs) },\n            Empty => {},\n        }\n    }\n    match boxes[0] {\n'
     '        Full(xs) => print("{xs[0]}"),\n        Empty => print("empty"),\n    }\n    0\n}\n', '1\n'),
    # ---- `get`, `first` and `last` (wolf-lang#1184's five destinations) ----
    ('get-store-first', 'store', 'fn main() -> int {\n    var rows = [[1, 2]]\n    var out = [[0, 0]]\n'
     '    out[0] = rows.first() else [9, 9]\n    out[0][0] = 7\n    print("{rows[0][0]}")\n    0\n}\n', '1\n'),
    ('get-bind-first', 'store', 'fn main() -> int {\n    var rows = [[1, 2]]\n    var a = rows.first() else [9, 9]\n'
     '    a[0] = 7\n    print("{rows[0][0]}")\n    0\n}\n', '1\n'),
    ('get-store-get', 'store', 'fn main() -> int {\n    var rows = [[1, 2]]\n    var out = [[0, 0]]\n'
     '    out[0] = rows.get(0) else [9, 9]\n    out[0][0] = 7\n    print("{rows[0][0]}")\n    0\n}\n', '1\n'),
    ('get-bind-last', 'store', 'fn main() -> int {\n    var rows = [[1, 2], [3, 4]]\n    var a = rows.last() else [9, 9]\n'
     '    a[0] = 7\n    print("{rows[1][0]}")\n    0\n}\n', '3\n'),
    ('get-source-write', 'store', 'fn main() -> int {\n    var rows = [[1, 2]]\n    let a = rows.first() else [9, 9]\n'
     '    rows[0][0] = 7\n    print("{a[0]}")\n    0\n}\n', '1\n'),
    # ---- the predicate's read positions, closed: each must emit exactly what it emitted before ----
    ('read-scalar-paths', 'read', 'struct R { n: int, items: List[int] }\nfn main() -> int {\n'
     '    let rs = [R { n: 1, items: [4, 5] }, R { n: 2, items: [6] }]\n    var t = 0\n    for r in rs {\n'
     '        t = t + r.n + r.items[0] + r.items.len\n        let k = r.n\n        t = t + k\n    }\n    print("{t}")\n    0\n}\n',
     '19\n'),
    ('read-method-receiver', 'read', 'fn main() -> int {\n' + ROWS2 + '    var t = 0\n    for row in rows {\n'
     '        t = t + row.len + (row.get(1) else 0) + (row.first() else 0)\n        print("{row.len}")\n    }\n'
     '    print("{t}")\n    0\n}\n', '2\n2\n14\n'),
    ('read-nested-for', 'read', 'fn main() -> int {\n' + ROWS2 + '    var t = 0\n    for row in rows {\n        for x in row {\n'
     '            t = t + x\n        }\n    }\n    print("{t}")\n    0\n}\n', '10\n'),
    ('read-nested-match', 'read', 'enum Box { Full(List[int]), Empty }\nfn main() -> int {\n'
     '    let boxes = [Box.Full([1, 2]), Box.Empty]\n    var t = 0\n    for b in boxes {\n        match b {\n'
     '            Full(xs) => { t = t + xs.len },\n            Empty => {},\n        }\n    }\n    print("{t}")\n    0\n}\n', '2\n'),
    ('read-argument', 'read', 'fn total(xs: List[int]) -> int {\n    var t = 0\n    for x in xs {\n        t = t + x\n    }\n    t\n}\n'
     'fn main() -> int {\n' + ROWS2 + '    var t = 0\n    for row in rows {\n        t = t + total(row)\n    }\n'
     '    print("{t}")\n    0\n}\n', '10\n'),
    ('read-copy-operand', 'read', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        let c = copy row\n'
     '        c[0] = 0\n    }\n' + SHOW2, '1 3\n'),
    ('read-push-argument', 'read', 'fn main() -> int {\n' + ROWS2 + '    var out = List[List[int]]()\n    for row in rows {\n'
     '        (mut out).push(row)\n    }\n    out[0][0] = 0\n    out[1][0] = 0\n' + SHOW2, '1 3\n'),
    ('read-list-literal', 'read', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        let one = [row]\n'
     '        one[0][0] = 0\n    }\n' + SHOW2, '1 3\n'),
    ('read-arm-binding', 'read', 'enum Box { Full(List[int]), Empty }\nfn main() -> int {\n    let b = Box.Full([1, 2])\n'
     '    match b {\n        Full(xs) => print("{xs[0]} {xs.len}"),\n        Empty => print("empty"),\n    }\n    0\n}\n', '1 2\n'),
    ('read-str-get', 'read', 'fn main() -> int {\n    let names = ["ada", "bo"]\n    let n = names.first() else ""\n'
     '    let m = names.get(1) else ""\n    print("{n} {m}")\n    0\n}\n', 'ada bo\n'),
    ('read-flat-get', 'read', 'fn main() -> int {\n    let xs = [4, 5, 6]\n    let a = xs.first() else 0\n'
     '    let b = xs.last() else 0\n    print("{a} {b}")\n    0\n}\n', '4 6\n'),
    # ---- a use form the predicate has no rule for: a tuple literal element. It must copy. ----
    ('unknown-tuple-element', 'unknown', 'fn main() -> int {\n' + ROWS2 + '    var t = 0\n    for row in rows {\n'
     '        let p = (row, 1)\n        t = t + p.1\n    }\n    print("{t} {rows[0][0]}")\n    0\n}\n', '2 1\n'),
    # ---- refusals that stay ----
    ('refuse-assign-binding', 'refuse', 'fn main() -> int {\n' + ROWS2 + '    for row in rows {\n        row = [0]\n    }\n    0\n}\n',
     ['E0410', 4, 9]),
    ('refuse-field-no-index', 'refuse', 'struct R { n: int }\nfn main() -> int {\n    let rs = [R { n: 1 }]\n    for r in rs {\n'
     '        r.n = 2\n    }\n    0\n}\n', ['E0410', 5, 9]),
    # [mem.tier0.mode.read] (wolf-lang#366): a match binding of a `read` parameter's payload is lent, and a write
    # through it that steps through a container is E1014.
    ('refuse-read-param-arm', 'refuse', 'enum E { A(List[int]), B }\nfn f(v: E) -> int {\n    match v {\n        A(xs) => {\n'
     '            xs[0] = 5\n            xs[0]\n        }\n        B => 0\n    }\n}\nfn main() -> int {\n    print("{f(E.A([1, 2]))}")\n'
     '    0\n}\n', ['E1014', 5, 13],
     dict(lupin='exit(0) 5\n')),  # lupin 0.1.63 accepts and prints 5: it does not enforce this clause
]

CASES += READ_CASES + read_twins(CASES)

# The cost rows (wolf-lang#1169: a loop that only reads its binding costs nothing new; one that stores through it pays
# one deep copy of the bound part an iteration), in the interpreter's logical byte ledger: the least `--bytes` that
# lets a program exit. Each pair differs only in one constant of the same width, so the FIR text, which the budget
# also reads, is the same length in both, and the difference is what the 32 more rows (or the one more copy) cost.
def _cost_source(n, body):
    return (f'fn main() {{\n    var rows = List[List[int]]()\n    var i = 0\n    while i < {n} {{\n'
            f'        (mut rows).push([i, i + 1])\n        i += 1\n    }}\n    var t = 0\n{body}'
            '    print("{t} {rows[0][0]}")\n}\n')


STORE_BODY = '    for row in rows {\n        row[0] = 7\n        t += row[0]\n    }\n'
READ_BODY = '    for row in rows {\n        t += 7 + row[0] - row[0]\n    }\n'
COST = {
    'build-64': (_cost_source(64, '    t = 7 * 64\n'), '448 0\n'),
    'build-96': (_cost_source(96, '    t = 7 * 96\n'), '672 0\n'),
    'read-64': (_cost_source(64, READ_BODY), '448 0\n'),
    'read-96': (_cost_source(96, READ_BODY), '672 0\n'),
    'store-64': (_cost_source(64, STORE_BODY), '448 0\n'),
    'store-96': (_cost_source(96, STORE_BODY), '672 0\n'),
    'copy-2': (_cost_source(64, '    var j = 0\n    while j < 2 {\n        var c = copy rows[0]\n        c[0] = 7\n'
                                '        t += c[0]\n        j += 1\n    }\n'), '14 0\n'),
    'copy-3': (_cost_source(64, '    var j = 0\n    while j < 3 {\n        var c = copy rows[0]\n        c[0] = 7\n'
                                '        t += c[0]\n        j += 1\n    }\n'), '21 0\n'),
}


def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def first_error(stderr):
    """fenrir's first diagnostic as [code, line, column]: `FILE:LINE:COLUMN: error[CODE]`."""
    m = re.search(rb':(\d+):(\d+): error\[([EF]\d{4})\]', stderr)
    return [m.group(3).decode(), int(m.group(1)), int(m.group(2))] if m else None


def reference(out):
    failures = 0
    for case in CASES:
        name, kind, source, answer = case[:4]
        extra = case[4] if len(case) > 4 else {}
        work = out / 'reference' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', work / 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', work / 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        if kind == 'refuse':
            code = answer[0]
            lupin_ok = f'{seen.get("verdict")} {seen.get("stdout_inline") or ""}' == extra['lupin'] if 'lupin' in extra \
                else seen.get('verdict') == f'fail({code})'
            ok = native.returncode != 0 and code.encode() in native.stderr and lupin_ok
        elif kind == 'scope':
            want = extra['reference']
            ok = native.returncode == 0 and native.stdout.decode(errors='replace') == want \
                and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == want
        else:
            ok = native.returncode == 0 and native.stdout.decode(errors='replace') == answer \
                and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == answer
        print(('PASS' if ok else 'FAIL') + f' own-values-reference-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}'),
              flush=True)
        failures += not ok
    for name, (source, answer) in COST.items():
        work = out / 'reference' / ('cost-' + name)
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', work / 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', work / 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        ok = native.returncode == 0 and native.stdout.decode(errors='replace') == answer \
            and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == answer
        print(('PASS' if ok else 'FAIL') + f' own-values-reference-cost-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r}; lupin {seen!r}'), flush=True)
        failures += not ok
    return failures


def least_budget(compiler, work):
    """The least `--bytes` that lets work/main.fir exit; every smaller budget is refused by name."""
    def exits(budget):
        report = work / 'least.txt'
        p = run([compiler, 'interpret', work / 'main.fir', '--steps', '20000000', '--bytes', str(budget),
                 '--report', report], work)
        text = report.read_text() if report.is_file() else ''
        if text == 'exit 0\n' and p.returncode == 0:
            return True
        assert text == 'refused FIR_MEMORY_BUDGET\n', (budget, p.returncode, text, p.stderr[:200])
        return False
    low, high = 0, 1 << 16
    while not exits(high):
        low, high = high, high * 2
        assert high <= 1 << 30, 'no budget lets the program exit'
    while high - low > 1:
        middle = (low + high) // 2
        if exits(middle):
            high = middle
        else:
            low = middle
    return high


def cost(compiler, out):
    """The two cost rows, on the interpreter (natively there is no ledger to read)."""
    least, failures = {}, 0
    for name, (source, answer) in COST.items():
        work = out / ('cost-' + name)
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)
        if fir.returncode != 0:
            print(f'FAIL own-values-cost-{name} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
            return 2
        (work / 'main.fir').write_bytes(fir.stdout)
        r = run([compiler, 'interpret', work / 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                 '--report', work / 'outcome.txt'], work)
        if r.stdout.decode(errors='replace') != answer:
            print(f'FAIL own-values-cost-{name}: printed {r.stdout[:80]!r}, wanted {answer!r}', flush=True)
            return 2
        least[name] = least_budget(compiler, work)
    rows = least['build-96'] - least['build-64']
    reading = least['read-96'] - least['read-64']
    storing = least['store-96'] - least['store-64']
    one = least['copy-3'] - least['copy-2']
    ok = reading == rows
    print(('PASS' if ok else 'FAIL') + f' own-values-read-loop-cost 32 more rows read cost {reading} bytes, '
          f'built and never walked {rows}' + ('' if ok else ': a loop that only reads costs bytes'), flush=True)
    failures += not ok
    ok = one > 0 and storing - reading == 32 * one
    print(('PASS' if ok else 'FAIL') + f' own-values-store-loop-cost 32 more rows stored through cost '
          f'{storing - reading} bytes over reading them, 32 x one copy {one}'
          + ('' if ok else ': a storing loop must pay one copy of its row an iteration'), flush=True)
    return failures + (not ok)


def seal(compiler, out_path):
    sealed = {}
    for case in CASES:
        name, kind, source, answer = case[:4]
        if kind not in ('read', 'unknown'):
            continue
        work = Path(os.environ.get('TMPDIR', '/tmp')) / 'own-values-seal' / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)  # relative: the FIR names its source file
        assert fir.returncode == 0, f'{name}: the compiler before the change refuses it ({fir.returncode})'
        sealed[name] = digest(fir.stdout)
        print(f'PASS own-values-seal {name}', flush=True)
    out_path.write_text(json.dumps(dict(format=1, scope='FIR text of the read and unknown rows, written by the compiler '
                                        'before fenrir#31', compiler_sha256=digest(Path(compiler).read_bytes()),
                                        rows=sealed), indent=1, sort_keys=True) + '\n')


def opcodes(fir):
    """How many instructions of each op the FIR text holds: the lines each `block` record counts."""
    counts, lines, i = {}, fir.decode().splitlines(), 0
    while i < len(lines):
        head = lines[i].split()
        i += 1
        if head and head[0] == 'block':
            for line in lines[i:i + int(head[-1])]:
                op = line.split()[0]
                counts[op] = counts.get(op, 0) + 1
            i += int(head[-1])
    return counts


def later_problems(record, sealed_digest, fir):
    """A read row a later stage moves on purpose: it starts from the seal, moved, and moved by exactly its change."""
    problems = []
    if record['fir_sha256'] != sealed_digest:
        problems.append('the later record does not start from the seal (its base digest differs)')
    if digest(fir) == record['fir_sha256']:
        problems.append('emits what it emitted at the later stage\'s base: the change is undone')
    want = dict(record['opcodes'])
    for op, delta in record['change'].items():
        want[op] = want.get(op, 0) + delta
    want = {op: n for op, n in want.items() if n}
    got = opcodes(fir)
    if got != want:
        moved = {op: got.get(op, 0) - want.get(op, 0) for op in sorted(set(got) | set(want)) if got.get(op, 0) != want.get(op, 0)}
        problems.append(f'opcode counts differ from the base with its change {record["change"]} by {moved}')
    return problems


def load_later():
    rows = {}
    for path in LATER:
        for name, record in json.loads(path.read_text())['rows'].items():
            assert name not in rows, f'{name}: in two later records'
            rows[name] = record
    return rows


def seal_later(compiler, out_path, name, change, scope):
    case = next(c for c in CASES if c[0] == name)
    work = Path(os.environ.get('TMPDIR', '/tmp')) / 'own-values-seal-later' / name
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(case[2])
    fir = run([compiler, '--emit=fir', 'main.lu'], work)  # relative: the FIR names its source file
    assert fir.returncode == 0, f'{name}: the base compiler refuses it ({fir.returncode})'
    assert not out_path.exists(), 'never overwrite a sealed record'
    out_path.write_text(json.dumps(dict(format=1, scope=scope, compiler_sha256=digest(Path(compiler).read_bytes()),
                                        rows={name: dict(fir_sha256=digest(fir.stdout), opcodes=opcodes(fir.stdout),
                                                         change=change)}), indent=1, sort_keys=True) + '\n')
    print(f'PASS own-values-seal-later {name} {change}', flush=True)


def selftest():
    base = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 3\nconst 1 0 1 7 0\ncall 4 0 1 1 1 0\nreturn 0 0 0 0\nend\n'
    gone = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 2\nconst 1 0 1 7 0\nreturn 0 0 0 0\nend\n'
    moved = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 3\ncall 4 0 1 1 0\nconst 1 0 1 7 0\nreturn 0 0 0 0\nend\n'
    record = dict(fir_sha256=digest(base), opcodes=opcodes(base), change={'call': -1})
    assert opcodes(base) == {'const': 1, 'call': 1, 'return': 1}
    cases = {
        'change-made-passes': (digest(base), gone, False),
        'change-undone-fails': (digest(base), base, True),
        'copy-gone-but-a-call-added-elsewhere-fails': (digest(base), moved, True),
        'record-off-the-seal-fails': (digest(b'other'), gone, True),
    }
    for label, (sealed_digest, fir, red) in cases.items():
        assert bool(later_problems(record, sealed_digest, fir)) == red, label
        print('PASS own-values-selftest-' + label, flush=True)


def check(compiler, engine, out):
    sealed = json.loads(SEAL.read_text())['rows']
    later = load_later()
    failures = 0
    for case in CASES:
        name, kind, source, answer = case[:4]
        work = out / name
        work.mkdir(parents=True, exist_ok=True)
        (work / 'main.lu').write_text(source)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)  # relative: the FIR names its source file
        if kind in ('refuse', 'scope'):
            got = first_error(fir.stderr)
            ok = fir.returncode == (2 if kind == 'refuse' else 4) and got == answer
            print(('PASS' if ok else 'FAIL') + f' own-values-{name} {answer[0]} at {answer[1]}:{answer[2]}'
                  + ('' if ok else f': exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if fir.returncode != 0:
            print(f'FAIL own-values-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
            failures += 1
            continue
        problems = []
        if kind == 'alias-read':
            wanted = case[4]['calls']
            got = calls_by_function(fir.stdout, len(wanted))
            if got != wanted:
                problems.append(f'user-function calls {got}, wanted {wanted}: the alias must not force a copy')
        if name in later:
            problems += later_problems(later[name], sealed[name], fir.stdout)
        elif kind in ('read', 'unknown'):
            same = digest(fir.stdout) == sealed[name]
            if kind == 'read' and not same:
                problems.append('a read position emitted something new (FIR differs from the seal)')
            if kind == 'unknown' and same:
                problems.append('an unknown use form emitted no copy (FIR equals the seal)')
        (work / 'main.fir').write_bytes(fir.stdout)
        if engine == 'interpreter':
            r = run([compiler, 'interpret', work / 'main.fir', '--steps', '20000000', '--bytes', str(64 << 20),
                     '--report', work / 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', work / 'main.lu', '-o', work / 'program'], work)
            if built.returncode != 0:
                print(f'FAIL own-values-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        if not (r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == answer):
            problems.append(f'exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {answer!r}')
        print(('PASS' if not problems else 'FAIL') + f' own-values-{name}-{engine} {kind}'
              + ('' if not problems else ': ' + '; '.join(problems)), flush=True)
        failures += bool(problems)
    if engine == 'interpreter':
        failures += cost(compiler, out)
    rows = len(CASES) + (2 if engine == 'interpreter' else 0)
    print(f'own-values: {rows} rows on the {engine}, {failures} failed', flush=True)
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('mode', choices=('check', 'seal', 'seal-later', 'selftest'))
    p.add_argument('--compiler', type=Path)
    p.add_argument('--engine', choices=('interpreter', 'native'))
    p.add_argument('--out', type=Path)
    p.add_argument('--reference', action='store_true')
    p.add_argument('--row')
    p.add_argument('--change', action='append', default=[])
    p.add_argument('--scope')
    a = p.parse_args()
    selftest()
    if a.mode == 'selftest':
        return 0
    if a.compiler is None or a.out is None:
        p.error('--compiler and --out are required')
    if a.mode == 'seal-later':
        change = {op: int(n) for op, n in (c.split('=') for c in a.change)}
        seal_later(a.compiler.resolve(), a.out.resolve(), a.row, change, a.scope)
        return 0
    if a.mode == 'seal':
        seal(a.compiler.resolve(), a.out.resolve())
        return 0
    out = a.out.resolve()
    failures = reference(out) if a.reference else 0
    failures += check(a.compiler.resolve(), a.engine, out)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
