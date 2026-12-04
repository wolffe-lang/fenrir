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
]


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
