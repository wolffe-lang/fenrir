#!/usr/bin/env python3
"""Several-file modules, stage 2: imports of directory modules under the package root (`[gram.item.use]`, D32).

`use NAME` binds the module of the directory `NAME` beside the entry, `use outer.inner` the one under `outer/`, and
`use … as alias` binds it under another name. A `pub` item of that module is reached as `NAME.item`; a private one is
E0304. An import used nowhere in its file is E0305, and modules that import each other are E0303.

The specification gives the syntax of `use` (`[gram.item.use]`), E0305 (10-types) and E0304 for statics
(`[mem.static.4]`). The rest has no chapter yet (wolf-lang#1262): how `use` finds a directory, nested paths, the
cycle error, and E0304 for a function. Those rows are spec-silent. Their oracle is the one answer wolf 0.2.42
(`wolf run`) and lupin 0.1.63 (`conform-run`) both give for the same tree, recorded here and rechecked by
`--reference`. A shape where the two tools disagree is not a row: an import used from another file of the module
that does not import it (wolf-interp#398), and a field without `pub` read from another module (wolf-lang#1267), stay
out until they are ruled.

Stage 4 adds a type of an imported module spelled as a type argument, `List[geometry.Point]()` and the like. The two
tools disagree on four refusals of that shape, which are not rows (wolf-interp#399): a private struct or a missing
item as the argument, an imported struct as a `Map` key, and a function as the argument.

Stage 5 adds an error row alias of an imported module, `T ! disk.IoErrors`, also as an entry of a braced row. A
private alias is E0304 at the start of the path in both tools. Not rows: a missing alias, where the tools disagree,
and a struct named as a row, which both tools run and fenrir refuses by name.

Kinds:
- `run`: fenrir compiles the entry with the modules it imports and runs it on the engine; the output is the
  references'. The FIR's blob 0 names the entry (fenrir's own facet).
- `refuse`: fenrir refuses with the code, in the file, at the line and column the references report.
- `outside`: a shape the two tools disagree on, which fenrir refuses by name (F0001) until it is ruled. No reference
  answer is recorded for it: wolf runs a `use` of an item and lupin answers `unsupported`; wolf refuses an unused
  `use std.fs` with E0305 and lupin runs it; lupin answers `unsupported` for `use a.{b, c}`.

  imports.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ENTRY = '//! check: run(exit=0)\n//! phase: run\n'
AREA = 'pub fn area(side: int) -> int {\n    side * side\n}\n'
POINT = 'pub struct Point {\n    pub x: int,\n    pub y: int,\n}\n'
MORE = ('struct Hidden {\n    v: int,\n}\n'
        'pub fn area(side: int) -> int {\n    side * side\n}\n'
        'pub enum Shape {\n    Square(int),\n    Dot,\n}\n'
        'pub fn dot() -> Shape {\n    Shape.Dot\n}\n')

DISK = ('/// The failure set every `disk` call raises from.\npub error IoErrors = {not_found, denied, io}\n'
        '/// The byte count behind `p`, or the tag it stands for.\npub fn size(p: str) -> int ! IoErrors {\n'
        '    if p == "missing" { return not_found }\n    if p == "locked" { return denied }\n    p.len\n}\n')
PRIVATE_DISK = ('/// The failure set, kept to this module.\nerror IoErrors = {not_found, io}\n'
                '/// The byte count behind `p`.\npub fn size(p: str) -> int ! IoErrors {\n'
                '    if p == "missing" { return not_found }\n    p.len\n}\n')
LIMITS = '/// A limit and its failures.\npub error Failure = {Limit(str, int), Internal(str)}\n'


def imported_main(body, use='use geometry'):
    return ENTRY + use + '\n\nfn main() {\n' + body + '}\n'


# (name, kind, files {path: text}; the entry is main.lu, answer: stdout for `run`, None for `refuse`)
CASES = [
    ('use-sibling-dir', 'run', {
        'main.lu': ENTRY + 'use geometry\n\nfn main() {\n    print("{geometry.area(3)}")\n}\n',
        'geometry/shapes.lu': AREA,
    }, '9\n'),
    ('use-two-files-in-module', 'run', {
        'main.lu': ENTRY + 'use geometry\n\nfn main() {\n    print("{geometry.area(3) + geometry.twice(2)}")\n}\n',
        'geometry/shapes.lu': AREA,
        'geometry/more.lu': 'pub fn twice(n: int) -> int {\n    helper(n) * 2\n}\nfn helper(n: int) -> int {\n    n\n}\n',
    }, '13\n'),
    ('module-private-inside', 'run', {
        'main.lu': ENTRY + 'use vault\n\nfn main() {\n    print("{vault.open()}")\n}\n',
        'vault/keys.lu': 'fn secret() -> int {\n    41\n}\npub fn open() -> int {\n    secret() + 1\n}\n',
    }, '42\n'),
    ('pub-struct-field', 'run', {
        'main.lu': ENTRY + 'use geometry\n\nfn main() {\n    let p = geometry.Point { x: 3, y: 4 }\n'
                   '    print("{p.x + geometry.norm1(p)}")\n}\n',
        'geometry/point.lu': 'pub struct Point { pub x: int, pub y: int }\n'
                             'pub fn norm1(p: Point) -> int {\n    p.x + p.y\n}\n',
    }, '10\n'),
    ('use-nested', 'run', {
        'main.lu': ENTRY + 'use outer.inner\n\nfn main() {\n    print("{inner.five()}")\n}\n',
        'outer/inner/five.lu': 'pub fn five() -> int {\n    5\n}\n',
    }, '5\n'),
    ('use-alias', 'run', {
        'main.lu': ENTRY + 'use geometry as g\n\nfn main() {\n    print("{g.area(2)}")\n}\n',
        'geometry/shapes.lu': AREA,
    }, '4\n'),
    ('leaf-twins', 'run', {
        'main.lu': ENTRY + 'use fmt.float\nuse math.float as mfloat\n\nfn main() {\n'
                   '    print("{float.probe(1)} {mfloat.probe(1)}")\n}\n',
        'fmt/float/float.lu': 'use math.float as mf\n\npub fn probe(v: int) -> int {\n    mf.probe(v) + 10\n}\n',
        'math/float/float.lu': 'pub fn probe(v: int) -> int {\n    v + 2\n}\n',
    }, '13 3\n'),
    ('qualified-type', 'run', {
        'main.lu': ENTRY + 'use geometry\n\nfn twice(p: geometry.Point) -> geometry.Point {\n'
                   '    geometry.Point { x: p.x * 2, y: p.y * 2 }\n}\n\nfn main() {\n'
                   '    let q: geometry.Point = twice(geometry.Point { x: 1, y: 2 })\n    print("{q.x + q.y}")\n}\n',
        'geometry/point.lu': 'pub struct Point { pub x: int, pub y: int }\n',
    }, '6\n'),
    ('mut-across-modules', 'run', {
        'main.lu': ENTRY + 'use lists\n\nfn main() {\n    var xs = [1, 2]\n    lists.grow(mut xs)\n'
                   '    print("{xs.len} {xs[2]}")\n}\n',
        'lists/grow.lu': 'pub fn grow(mut xs: List[int]) {\n    (mut xs).push(9)\n}\n',
    }, '3 9\n'),
    ('for-binding-across-modules', 'run', {
        'main.lu': ENTRY + 'use lists\n\nfn main() {\n    var total = 0\n    for row in [[1, 2], [3]] {\n'
                   '        total += lists.sum(row)\n    }\n    print("{total}")\n}\n',
        'lists/sum.lu': 'pub fn sum(xs: List[int]) -> int {\n    var t = 0\n    for x in xs {\n        t += x\n'
                        '    }\n    t\n}\n',
    }, '6\n'),
    # A type of an imported module as a type argument (stage 4): `List[name.Type]()`, `Map[K, name.Type]()`, nested,
    # in a tuple, through an alias, and as a field's type and initialiser.
    ('list-of-imported-struct', 'run', {
        'main.lu': imported_main('    var l = List[geometry.Point]()\n    (mut l).push(geometry.Point { x: 3, y: 4 })\n'
                                 '    (mut l).push(geometry.Point { x: 10, y: 20 })\n    print("{l.len} {l[0].x + l[1].y}")\n'),
        'geometry/point.lu': POINT,
    }, '2 23\n'),
    ('only-in-the-argument', 'run', {
        'main.lu': imported_main('    let l = List[geometry.Point]()\n    print("{l.len}")\n'),
        'geometry/point.lu': POINT,
    }, '0\n'),
    ('map-of-imported-struct', 'run', {
        'main.lu': imported_main('    var m = Map[str, geometry.Point]()\n    m["a"] = geometry.Point { x: 5, y: 6 }\n'
                                 '    m["b"] = geometry.Point { x: 7, y: 8 }\n    print("{m.len}")\n'),
        'geometry/point.lu': POINT,
    }, '2\n'),
    ('nested-list', 'run', {
        'main.lu': imported_main('    var l = List[List[geometry.Point]]()\n    (mut l).push([geometry.Point { x: 1, y: 2 }])\n'
                                 '    print("{l.len} {l[0][0].y}")\n'),
        'geometry/point.lu': POINT,
    }, '1 2\n'),
    ('tuple-element', 'run', {
        'main.lu': imported_main('    var l = List[(int, geometry.Point)]()\n    (mut l).push((7, geometry.Point { x: 1, y: 2 }))\n'
                                 '    print("{l.len} {l[0].0}")\n'),
        'geometry/point.lu': POINT,
    }, '1 7\n'),
    ('aliased-module', 'run', {
        'main.lu': imported_main('    var l = List[g.Point]()\n    (mut l).push(g.Point { x: 8, y: 9 })\n    print("{l[0].x}")\n',
                                 use='use geometry as g'),
        'geometry/point.lu': POINT,
    }, '8\n'),
    ('imported-enum-element', 'run', {
        'main.lu': imported_main('    var l = List[geometry.Shape]()\n    (mut l).push(geometry.dot())\n    print("{l.len}")\n'),
        'geometry/point.lu': POINT + MORE,
    }, '1\n'),
    ('struct-field-initializer', 'run', {
        'main.lu': ENTRY + 'use geometry\n\nstruct Bag {\n    items: List[geometry.Point],\n}\n\nfn main() {\n'
                   '    var b = Bag { items: List[geometry.Point]() }\n    (mut b.items).push(geometry.Point { x: 2, y: 3 })\n'
                   '    print("{b.items.len} {b.items[0].y}")\n}\n',
        'geometry/point.lu': POINT,
    }, '1 3\n'),
    # An error row alias of an imported module (stage 5): `T ! module.Alias`, also as an entry of a braced row.
    ('qualified-row-alias', 'run', {
        'main.lu': ENTRY + 'use disk\n\nfn probe(p: str) -> int ! disk.IoErrors {\n    let n = disk.size(p)?\n    n\n}\n\n'
                   'fn main() {\n    let a = probe("missing") else |e| { print("tag: {e}"); 0 }\n'
                   '    print("{a} {probe("four") else 0}")\n}\n',
        'disk/d.lu': DISK,
    }, 'tag: not_found\n0 4\n'),
    ('only-in-the-row', 'run', {
        'main.lu': ENTRY + 'use disk\n\nfn guard(p: str) -> int ! disk.IoErrors {\n    if p == "" { return denied }\n    1\n}\n\n'
                   'fn main() {\n    print("{guard("") else 9} {guard("x") else 9}")\n}\n',
        'disk/d.lu': DISK,
    }, '9 1\n'),
    ('aliased-module-row', 'run', {
        'main.lu': ENTRY + 'use disk as d\n\nfn probe(p: str) -> int ! d.IoErrors {\n    let n = d.size(p)?\n    n + 1\n}\n\n'
                   'fn main() {\n    print("{probe("ab") else 0} {probe("locked") else 0}")\n}\n',
        'disk/d.lu': DISK,
    }, '3 0\n'),
    ('payload-tags', 'run', {
        'main.lu': ENTRY + 'use limits\n\nfn grab(n: int) -> int ! limits.Failure {\n'
                   '    if n > 3 { return Limit("cells", n) }\n    if n < 0 { return Internal("negative") }\n    n\n}\n\n'
                   'fn main() {\n    print("{grab(2) else 0} {grab(5) else 0} {grab(-1) else 7}")\n}\n',
        'limits/l.lu': LIMITS,
    }, '2 0 7\n'),
    ('unit-result', 'run', {
        'main.lu': ENTRY + 'use disk\n\nfn check(p: str) -> () ! disk.IoErrors {\n    if p == "" { return io }\n}\n\n'
                   'fn run(p: str) -> int ! disk.IoErrors {\n    check("x")?\n    check(p)?\n    1\n}\n\n'
                   'fn main() {\n    print("{run("y") else 0} {run("") else 0}")\n}\n',
        'disk/d.lu': DISK,
    }, '1 0\n'),
    ('alias-entry-in-a-row', 'run', {
        'main.lu': ENTRY + 'use disk\n\nfn probe(p: str) -> int ! {disk.IoErrors, timeout} {\n'
                   '    if p == "slow" { return timeout }\n    let n = disk.size(p)?\n    n\n}\n\n'
                   'fn main() {\n    print("{probe("slow") else 0} {probe("abc") else 0}")\n}\n',
        'disk/d.lu': DISK,
    }, '0 3\n'),
    ('private-alias', 'refuse', {
        'main.lu': ENTRY + 'use disk\n\nfn probe(p: str) -> int ! disk.IoErrors {\n    let n = disk.size(p)?\n    n\n}\n\n'
                   'fn main() {\n    print("{probe("abc") else 0}")\n}\n',
        'disk/d.lu': PRIVATE_DISK,
    }, None),
    # A list made by an imported module's function is made where it is declared ([mem.region.escape], stage 7).
    ('imported-call-result', 'run', {
        'main.lu': ENTRY + 'use lists\n\nfn main() {\n    var out = List[str]()\n    region s {\n'
                   '        var xs = lists.fresh()\n        region t {\n            (mut xs).push(copy "z{3}")\n'
                   '        }\n        out = copy xs\n    }\n    print("{out.len} {out[0]}")\n}\n',
        'lists/l.lu': '/// A fresh list.\npub fn fresh() -> List[str] {\n    List[str]()\n}\n',
    }, '1 z3\n'),
    ('private-item', 'refuse', {
        'main.lu': ENTRY + 'use vault\n\nfn main() {\n    print("{vault.secret()}")\n}\n',
        'vault/keys.lu': 'fn secret() -> int {\n    41\n}\npub fn open() -> int {\n    secret()\n}\n',
    }, None),
    ('unused-import', 'refuse', {
        'main.lu': ENTRY + 'use tools\n\nfn main() {\n    print("0")\n}\n',
        'tools/kit.lu': 'pub fn sharpen() -> int {\n    1\n}\n',
    }, None),
    ('use-item', 'outside', {
        'main.lu': ENTRY + 'use geometry.area\n\nfn main() {\n    print("{area(3)}")\n}\n',
        'geometry/shapes.lu': AREA,
    }, None),
    ('use-items', 'outside', {
        'main.lu': ENTRY + 'use geometry.{area}\n\nfn main() {\n    print("{area(3)}")\n}\n',
        'geometry/shapes.lu': AREA,
    }, None),
    ('use-std', 'outside', {
        'main.lu': ENTRY + 'use std.fs\n\nfn main() {\n    print("1")\n}\n',
    }, None),
    ('cycle', 'refuse', {
        'main.lu': ENTRY + 'use alpha\n\nfn main() {\n    print("{alpha.ping(3)}")\n}\n',
        'alpha/a.lu': 'use beta\n\npub fn ping(n: int) -> int {\n    if n == 0 { 0 } else { beta.pong(n - 1) }\n}\n',
        'beta/b.lu': 'use alpha\n\npub fn pong(n: int) -> int {\n    if n == 0 { 1 } else { alpha.ping(n - 1) }\n}\n',
    }, None),
]

# fenrir's refusal of each `outside` row, by name: [file, code, line, column, construct].
OUTSIDE = {
    'use-item': ['main.lu', 'F0001', 3, 1, '`use` of an item'],
    'use-items': ['main.lu', 'F0001', 3, 15, '`use` of items'],
    'use-std': ['main.lu', 'F0001', 3, 1, '`use std`'],
}

# The answer both references give for each `refuse` row, [file, code, line, column], as measured.
REFUSALS = {
    'private-item': ['main.lu', 'E0304', 6, 19],
    'unused-import': ['main.lu', 'E0305', 3, 5],
    'cycle': ['beta/b.lu', 'E0303', 1, 1],
    'private-alias': ['main.lu', 'E0304', 5, 27],
}

def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def tree(out, name, files):
    work = out / name
    if work.exists():
        for old in sorted(work.rglob('*'), reverse=True):
            old.unlink() if old.is_file() else old.rmdir()
    work.mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text)
    return work


def wolf_site(stderr):
    """wolf's first error, warnings skipped: [file, code, line, column] from its `-->` line."""
    text = stderr.decode(errors='replace')
    m = re.search(r'^error\[([EF]\d{4})\][^\n]*\n\s*-->\s*(?:\./)?([\w./]+\.lu):(\d+):(\d+)', text, re.M)
    return [m.group(2), m.group(1), int(m.group(3)), int(m.group(4))] if m else None


def lupin_site(seen, work):
    """lupin's first error: [file, code, line, column], its span placed in the file its record names."""
    errors = [d for d in seen.get('diagnostics') or [] if d.get('severity') == 'error']
    if not errors:
        return None
    first = min(errors, key=lambda d: (d.get('file', 0), d['span'][0]))
    name = (seen.get('files') or ['main.lu'])[first.get('file', 0)]
    prefix = (work / name).read_bytes()[:first['span'][0]].decode(errors='replace')
    return [name, first['code'], prefix.count('\n') + 1, len(prefix) - (prefix.rfind('\n') + 1) + 1]


def fenrir_site(stderr):
    """fenrir's first diagnostic, `FILE:LINE:COLUMN: error[CODE]`, as [file, code, line, column]."""
    m = re.search(rb'^(?:\./)?([\w./]+\.lu):(\d+):(\d+): error\[([EF]\d{4})\]', stderr, re.M)
    return [m.group(1).decode(), m.group(4).decode(), int(m.group(2)), int(m.group(3))] if m else None


def reference(out):
    failures = 0
    for name, kind, files, answer in CASES:
        if kind == 'outside':
            continue
        work = tree(out / 'reference', name, files)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        if kind == 'run':
            ok = native.returncode == 0 and native.stdout.decode(errors='replace') == answer \
                and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == answer
            detail = f'wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:200]!r}; lupin {seen!r:.300}'
        else:
            want = REFUSALS.get(name)
            got, theirs = wolf_site(native.stderr), lupin_site(seen, work)
            ok = native.returncode != 0 and got == want and theirs == want and seen.get('verdict') == f'fail({want[1]})'
            detail = f'wolf {got}, lupin {theirs} {seen.get("verdict")} (recorded {want})'
        print(('PASS' if ok else 'FAIL') + f' imports-reference-{name}' + ('' if ok else ': ' + detail), flush=True)
        failures += not ok
    return failures


def check(compiler, engine, out):
    failures = 0
    for name, kind, files, answer in CASES:
        work = tree(out, name, files)
        fir = run([compiler, '--emit=fir', 'main.lu'], work)
        if kind == 'outside':
            want = OUTSIDE[name]
            got = fenrir_site(fir.stderr)
            named = re.search(rb'not yet in fenrir: (.*) \(bytes', fir.stderr)
            ok = fir.returncode == 4 and got == want[:4] and named is not None and named.group(1).decode() == want[4]
            print(('PASS' if ok else 'FAIL') + f' imports-{name}-{engine} {want}'
                  + ('' if ok else f': exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if kind == 'refuse':
            want = REFUSALS.get(name)
            got = fenrir_site(fir.stderr)
            ok = fir.returncode != 0 and got == want
            print(('PASS' if ok else 'FAIL') + f' imports-{name}-{engine} {want}'
                  + ('' if ok else f': exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if fir.returncode != 0:
            print(f'FAIL imports-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
            failures += 1
            continue
        blobs = [(bytes.fromhex(line[5:]) if line[5:] != '-' else b'').decode(errors='replace')
                 for line in fir.stdout.decode(errors='replace').splitlines() if line.startswith('blob ')]
        if blobs[:1] != ['main.lu']:
            print(f'FAIL imports-{name}-{engine} FIR blob 0 is {blobs[:1]}, not the entry main.lu', flush=True)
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
                print(f'FAIL imports-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == answer
        print(('PASS' if ok else 'FAIL') + f' imports-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {answer!r}'), flush=True)
        failures += not ok
    print(f'imports: {len(CASES)} rows on the {engine}, {failures} failed', flush=True)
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
