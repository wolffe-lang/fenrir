"""Immutable path aliases: read proofs and escapes at the original copy boundary."""

# calls names the entry wrapper and source functions, excluding generated copy helpers. These are the exact
# post-rule counts, frozen from the compiler before implementation with the disposable rule applied.
READ_CASES = [
    ('let-read-parameter-entry', 'alias-read',
     'fn size(xs: List[int]) -> int {\n    let ys = xs\n    ys.len\n}\n'
     'fn main() { print("{size([1, 2, 3])}") }\n', '3\n', {'calls': [1, 0, 1]}),
    ('let-read-chain-entry', 'alias-read',
     'fn size(xs: List[int]) -> int {\n    let a: List[int] = (xs)\n'
     '    let b = a, c = b\n    c.len\n}\n'
     'fn main() { print("{size([1, 2, 3])}") }\n', '3\n', {'calls': [1, 0, 1]}),
    ('let-read-shadow-entry', 'alias-read',
     'fn size(xs: List[int]) -> int {\n    let a = xs\n    let xs = a\n    xs.len\n}\n'
     'fn main() { print("{size([1, 2, 3])}") }\n', '3\n', {'calls': [1, 0, 1]}),
    ('let-read-for-binding', 'alias-read',
     'fn main() {\n    let rows = [[1, 2], [3]]\n    var n = 0\n'
     '    for row in rows {\n        let a = row\n        n += a.len\n    }\n'
     '    print("{n}")\n}\n', '3\n', {'calls': [1, 2]}),
    ('let-read-arm-binding', 'alias-read',
     'enum E { Full(List[int]), Empty }\nfn main() {\n    let box = E.Full([1, 2])\n'
     '    match box {\n        Full(xs) => { let a = xs; print("{a.len}") },\n'
     '        Empty => print("empty"),\n    }\n}\n', '2\n', {'calls': [1, 0]}),
    ('let-alias-escape-chain', 'store',
     'fn first(rows: List[List[int]]) -> List[int] {\n    for row in rows {\n'
     '        let a = row\n        let b = a\n        return b\n    }\n    [0]\n}\n'
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    let f = first(rows)\n'
     '    f[0] = 0\n    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-write-chain', 'store',
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        let b = a\n        b[0] = 0\n    }\n'
     '    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-var-chain', 'store',
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        var b = a\n        (mut b).push(9)\n    }\n'
     '    print("{rows[0].len} {rows[1].len}")\n}\n', '2 2\n'),
    ('let-alias-tuple-escape', 'store',
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        let pair = (a, 0)\n        let (b, _) = pair\n        b[0] = 0\n    }\n'
     '    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-take-chain', 'store',
     'fn zap(take xs: List[int]) { xs[0] = 0 }\n'
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        let b = a\n        zap(take b)\n    }\n'
     '    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-defer-write', 'store',
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        defer { a[0] = 0 }\n    }\n'
     '    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-mut-receiver', 'store',
     'fn main() {\n    let rows = [[1, 2], [3, 4]]\n    for row in rows {\n'
     '        let a = row\n        (mut a).push(9)\n    }\n'
     '    print("{rows[0].len} {rows[1].len}")\n}\n', '2 2\n'),
    ('let-alias-struct-escape', 'store',
     'struct Box { items: List[int] }\nfn main() {\n    let rows = [[1, 2], [3, 4]]\n'
     '    for row in rows {\n        let a = row\n        let box = Box { items: a }\n'
     '        box.items[0] = 0\n    }\n    print("{rows[0][0]} {rows[1][0]}")\n}\n', '1 3\n'),
    ('let-alias-take-field-later-write', 'store',
     'struct Row { left: List[int], right: List[int] }\n'
     'fn zap(take xs: List[int], n: int) { xs[0] = n }\nfn main() {\n'
     '    let rows = [Row { left: [1, 2], right: [5, 6] }, Row { left: [3, 4], right: [7, 8] }]\n'
     '    for row in rows {\n        let a = row\n        let b = a.left\n        let c = a.right\n'
     '        zap(take b, { c[0] = 9; 0 })\n    }\n'
     '    print("{rows[0].left[0]} {rows[0].right[0]} {rows[1].left[0]} {rows[1].right[0]}")\n}\n',
     '1 5 3 7\n'),
]


def read_twins(cases):
    # These read positions already have sealed rows. Through an extra path alias, they must keep exactly those
    # rows' source-function calls, not introduce a second boundary copy. No earlier source or seal is changed.
    calls = {'read-method-receiver': [1, 2], 'read-nested-for': [1, 2], 'read-nested-match': [1, 2],
             'read-argument': [1, 0, 3], 'read-copy-operand': [1, 3],
             'read-push-argument': [1, 3], 'read-list-literal': [1, 3]}
    out = []
    for case in cases:
        name, kind, source, answer = case[:4]
        if name not in calls:
            continue
        old = 'for b in boxes {\n' if name == 'read-nested-match' else 'for row in rows {\n'
        binder = 'b' if name == 'read-nested-match' else 'row'
        collection = 'boxes' if name == 'read-nested-match' else 'rows'
        assert source.count(old) == 1, name
        twin = source.replace(old, f'for original in {collection} {{\n        let {binder} = original\n')
        out.append(('let-alias-' + name, 'alias-read', twin, answer, {'calls': calls[name]}))
    assert len(out) == len(calls)
    return out


def cost_source(body):
    return ('fn size(xs: List[int]) -> int {\n' + body + '\n}\nfn main() {\n'
            '    var xs = List[int]()\n    var i = 0\n    while i < 4096 {\n'
            '        (mut xs).push(i % 7)\n        i += 1\n    }\n'
            '    var total = 0\n    var k = 0\n    while k < 32 {\n'
            '        total += size(xs)\n        k += 1\n    }\n    print("{total}")\n}\n')


COST_CASES = [
    ('let-read-direct-control', 'charge', cost_source('    xs.len'), '131072\n', 80000),
    ('let-read-copy-charge', 'charge', cost_source('    let ys = xs\n    ys.len'), '131072\n', 80000),
    ('let-read-chain-copy-charge', 'charge', cost_source('    let ys = xs\n    let zs = ys\n    zs.len'), '131072\n', 80000),
    ('let-read-explicit-copy-control', 'copy-control', cost_source('    let ys = copy xs\n    ys.len'), '131072\n', 1000000),
]
