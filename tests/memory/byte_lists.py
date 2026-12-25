#!/usr/bin/env -S python3 -I
"""Frozen packed-byte list rows. Run both engines; refusals are failures, never skips.

The edition-7 rejection must name edition 8, and an edition-8 old-only
module must print its minimal edition. A named released-interpreter capability
gap is pinned without parity credit; the candidate still executes that row on
both engines. Source value rows can already pass
before storage is repaired; their separate shape checks and ledger rows
expose the missing packed representation without inventing a wrong value.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
LEDGER = 'payload 65536 | holds_payload true | growth_bound true | width_retired true | small true | monotone true\n'
PUSH = '''    var xs = List[byte]()
    (mut xs).push(0 as byte)
    (mut xs).push(127 as byte)
    (mut xs).push(128 as byte)
    (mut xs).push(255 as byte)
'''
SOURCES = [
    ('byte-adapter', '''type Octet = distinct byte
fn main() {
    var xs = List[Octet]()
    (mut xs).push((128 as byte) as Octet)
    let value = (xs[0] as byte) as int
    print("{value}")
}
''', '128\n'),
    ('enum-copy', '''enum E { A(List[byte]), B }
fn first(e: E) -> int { match e { A(xs) => xs[0] as int, B => -1 } }
fn change(mut e: E) {
    match e {
        A(xs) => {
            var ys = move xs
            ys[0] = 255 as byte
            e = E.A(move ys)
        },
        B => { e = E.B }
    }
}
fn main() {
    let a = E.A([128 as byte])
    var b = copy a
    change(mut b)
    print("{first(a)} {first(b)}")
}
''', '128 255\n'),
    ('values', 'fn main() {\n' + PUSH + '''    print("{xs[0] as int} {xs[1] as int} {xs[2] as int} {xs[3] as int}")
}
''', '0 127 128 255\n'),
    ('copy-slice', 'fn main() {\n' + PUSH + '''    var ys = copy xs
    ys[0] = 255 as byte
    var zs = xs[1..4]
    zs[0] = 0 as byte
    print("{xs[0] as int} {xs[1] as int} {ys[0] as int} {zs[0] as int}")
}
''', '0 127 255 0\n'),
    ('options-reset', 'fn main() {\n' + PUSH + '''    let read = xs.get(2) else 0 as byte
    let last = (mut xs).pop() else 0 as byte
    (mut xs).reserve(32)
    (mut xs).reset()
    let empty = (mut xs).pop() else 17 as byte
    (mut xs).push(128 as byte)
    print("{read as int} {last as int} {empty as int} {xs[0] as int}")
}
''', '128 255 17 128\n'),
    ('materialized-text', '''fn main() {
    var xs = "AZ".bytes()
    let s = str_from_utf8(xs) else "bad"
    xs[0] = 90 as byte
    let where = bytes_find(xs, 90 as byte, 0) else -1
    let count = bytes_count(xs, 90 as byte)
    print("{s} {xs[0] as int} {where} {count}")
}
''', 'AZ 90 0 2\n'),
    ('outer-copy-width', '''fn main() {
    region dest {
        var keep = List[byte]()
        region source {
            var xs = List[byte]()
            for i in 0..1024 { (mut xs).push((i % 256) as byte) }
            keep = copy xs
            xs[0] = 17 as byte
        }
        print("{keep[0] as int} {keep[127] as int} {keep[128] as int} {keep[255] as int}")
    }
}
''', '0 127 128 255\n'),
]


def module(edition, shapes, code, slots=()):
    slot_text = ''.join(' ' + str(ty) for ty in slots)
    return (f'fir {edition}\nblobs 1\nblob ' + b'byte-list.lu'.hex() + '\nsites 1\nsite 0 1 1\n'
            + f'shapes {len(shapes)}\n' + ''.join(x + '\n' for x in shapes)
            + f'functions 1\nfunction 1 0 {len(slots)}{slot_text} 1\nblock 0 ' + str(len(code)) + '\n'
            + ''.join(x + '\n' for x in code) + 'end\n')


def minimal(edition):
    text = module(edition, [], ['const 1 0 1 0 0', 'return 0 0 0 1 0'])
    return text.replace('shapes 0\n', 'structs 0\n') if edition == 1 else text


def packed_values():
    code = ['list 10 0 0 0']
    values = [0, 127, 128, 255, -1, 256, 511]
    next_value = 1
    for value in values:
        code += [f'const 1 0 1 {value} 0', f'push 0 0 0 2 0 {next_value}']
        next_value += 2
    for index in range(len(values)):
        code += [f'const 1 0 1 {index} 0', f'get 1 0 0 2 0 {next_value}',
                 f'print 0 0 0 1 {next_value + 1}']
        next_value += 3
    code += ['const 1 0 1 0 0', f'return 0 0 0 1 {next_value}']
    return module(8, ['bytes 1 1'], code), '0\n127\n128\n255\n255\n0\n255\n'


def helper(params, blocks):
    text = 'function 1 ' + str(len(params)) + ''.join(' ' + str(ty) for ty in params) + ' 0 ' + str(len(blocks)) + '\n'
    for types, code in blocks:
        text += 'block ' + str(len(types)) + ''.join(' ' + str(ty) for ty in types) + ' ' + str(len(code)) + '\n'
        text += ''.join(line + '\n' for line in code)
    return text


def warm_get():
    # Calls have the same base pointer and the two callees place their int
    # result at the same offset. Seed all eight bytes immediately before a
    # one-byte runtime read: an uninitialized high word cannot pass by luck.
    code = ['list 10 0 0 0', 'const 1 0 1 0 0', 'const 1 0 1 0 0', 'push 0 0 0 2 0 2',
            'const 1 0 1 1 0', 'slice 10 0 0 3 0 1 4']
    n = len(code)
    for value in (0, 127, 128, 255, -1, 256, 511):
        code += [f'const 1 0 1 {value} 0', f'set 0 0 0 3 5 1 {n}',
                 'call 1 0 1 1 1 5', 'call 1 0 1 2 1 5', f'print 0 0 0 1 {n + 3}']
        n += 5
    code += ['const 1 0 1 0 0', f'return 0 0 0 1 {n}']
    text = module(8, ['bytes 1 1'], code).replace('functions 1\n', 'functions 3\n')
    seed = helper([10], [([10], ['const 1 0 1 0 0', 'const 1 0 1 -1 0', 'return 0 0 0 1 2'])])
    read = helper([10], [([10], ['const 1 0 1 0 0', 'get 1 0 0 2 0 1', 'return 0 0 0 1 2'])])
    return text.replace('end\n', seed + read + 'end\n'), '0\n127\n128\n255\n255\n0\n255\n'


def warm_options():
    shapes = ['bytes 1 1', 'struct 1 1', 'struct 0', 'enum 2 11 12']
    code = ['list 10 0 0 0']
    n = len(code)
    for value in (0, 127, 128, 255, -1, 256, 511):
        code += [f'const 1 0 1 {value} 0', f'push 0 0 0 2 0 {n}',
                 'call 1 0 1 1 1 0', 'call 1 0 1 2 1 0', f'print 0 0 0 1 {n + 3}',
                 'call 1 0 1 1 1 0', 'call 1 0 1 3 1 0', f'print 0 0 0 1 {n + 6}']
        n += 8
    code += ['const 1 0 1 0 0', f'return 0 0 0 1 {n}']
    text = module(8, shapes, code).replace('functions 1\n', 'functions 4\n')
    seed = helper([10], [([10], ['const 1 0 1 -1 0', 'struct 11 0 0 1 1', 'enum 13 0 1 0 1 2',
                                 'const 1 0 1 0 0', 'return 0 0 0 1 4'])])
    def reader(op):
        instruction = 'read 13 0 0 2 0 1' if op == 'read' else 'pop 13 0 0 1 0'
        return helper([10], [([10], ['const 1 0 1 0 0', 'const 1 0 1 0 0', instruction,
                                      'case 0 0 4 0 1 2 0 1 3']),
                             ([11], ['field 1 0 1 0 1 0', 'return 0 0 0 1 1']),
                             ([], ['const 1 0 1 -2 0', 'return 0 0 0 1 0'])])
    return text.replace('end\n', seed + reader('read') + reader('pop') + 'end\n'), '0\n0\n127\n127\n128\n128\n255\n255\n255\n255\n0\n0\n255\n255\n'


def packed_scans():
    shapes = ['bytes 1 1', 'struct 1 1', 'struct 0', 'enum 2 11 12']
    code = ['list 10 0 0 0']
    for value in (0, 128, 255):
        n = len(code)
        code += [f'const 1 0 1 {value} 0', f'push 0 0 0 2 0 {n}']
    for needle in (0, 128, 255, -1, 256, 511):
        n = len(code)
        code += [f'const 1 0 1 {needle} 0', f'text 1 0 2 19 0 2 0 {n}',
                 f'print 0 0 0 1 {n + 1}', f'call 1 0 1 1 2 0 {n}',
                 f'print 0 0 0 1 {n + 3}']
    n = len(code)
    code += ['clear 0 0 0 1 0', 'const 1 0 1 255 0',
             f'text 1 0 2 19 0 2 0 {n + 1}', f'print 0 0 0 1 {n + 2}',
             f'call 1 0 1 1 2 0 {n + 1}', f'print 0 0 0 1 {n + 4}',
             'const 1 0 1 0 0', f'return 0 0 0 1 {n + 6}']
    text = module(8, shapes, code).replace('functions 1\n', 'functions 2\n')
    find = helper([10, 1], [([10, 1], ['const 1 0 1 0 0', 'text 13 0 2 18 0 3 0 1 2',
                                      'case 0 0 4 0 1 2 0 1 3']),
                            ([11], ['field 1 0 1 0 1 0', 'return 0 0 0 1 1']),
                            ([], ['const 1 0 1 -1 0', 'return 0 0 0 1 0'])])
    return text.replace('end\n', find + 'end\n'), '1\n0\n1\n1\n1\n2\n0\n-1\n0\n-1\n0\n-1\n0\n-1\n'


def malformed_rows():
    zero = 'const 1 0 1 0 0'

    def done(body):
        return body + [zero, f'return 0 0 0 1 {len(body)}']

    empty = done([])
    for name, shape in (
            ('field-count-zero', 'bytes 0'), ('field-count-two', 'bytes 2 1 1'),
            ('carrier-u8', 'bytes 1 7'), ('carrier-unit', 'bytes 1 0'),
            ('carrier-list', 'bytes 1 4'), ('unknown-kind', 'octets 1 1'),
            ('legacy-list-int-alias', 'list 1 1')):
        yield name, module(8, [shape], empty), 'FIR_TYPE'
    shapes = ['bytes 1 1']
    start = ['list 10 0 0 0', zero]
    for name, body, error in (
            ('push-arity', start + ['push 0 0 0 1 0'], 'FIR_ARITY'),
            ('push-list-type', start + ['push 0 0 0 2 1 1'], 'FIR_TYPE'),
            ('push-value-type', start + ['push 0 0 0 2 0 0'], 'FIR_TYPE'),
            ('get-result-type', start + ['get 7 0 0 2 0 1'], 'FIR_TYPE'),
            ('get-index-type', ['list 10 0 0 0', 'const 2 0 1 0 0', 'get 1 0 0 2 0 1'], 'FIR_TYPE'),
            ('slice-result-type', start + ['slice 4 0 0 3 0 1 1'], 'FIR_TYPE'),
            ('text13-scalar-bytes', ['string 3 0 1 0 0', zero, 'text 10 0 2 13 1 3 0 1 1'], 'FIR_TYPE'),
            ('text18-option-result', start + ['text 1 0 2 18 0 3 0 1 1'], 'FIR_TYPE'),
            ('text19-result-type', start + ['text 7 0 2 19 0 2 0 1'], 'FIR_TYPE'),
            ('text-mode', ['string 3 0 1 0 0', zero, 'text 10 0 2 13 2 3 0 1 1'], 'FIR_LITERAL'),
            ('text-operation', ['text 1 0 2 20 0 0'], 'FIR_OPCODE'),
            ('text-arity', start + ['text 1 0 3 19 0 0 2 0 1'], 'FIR_ARITY'),
            ('site', ['list 10 99 0 0'], 'FIR_SITE'),
            ('dominance', start + ['get 1 0 0 2 0 99'], 'FIR_DOMINANCE')):
        yield name, module(8, shapes, done(body)), error
    yield 'store-legacy-slot', module(8, shapes, done(['list 10 0 0 0', 'store 0 0 1 0 1 0']), (4,)), 'FIR_TYPE'
    yield 'load-legacy-result', module(8, shapes, done(['load 4 0 1 0 0']), (10,)), 'FIR_TYPE'
    yield 'field-path-through-bytes', module(8, shapes, done(['load 10 0 2 0 0 0']), (10,)), 'FIR_TYPE'
    yield 'text13-other-list', module(8, shapes + ['list 1 7'],
          done(['string 3 0 1 0 0', zero, 'text 11 0 2 13 0 3 0 1 1'])), 'FIR_TYPE'
    option_str = shapes + ['struct 1 3', 'struct 0', 'enum 2 11 12', 'list 1 7']
    yield 'text16-other-list', module(8, option_str, done(['list 14 0 0 0', 'text 13 0 2 16 0 1 0'])), 'FIR_TYPE'
    option_int = shapes + ['struct 1 1', 'struct 0', 'enum 2 11 12']
    yield 'text16-option-payload', module(8, option_int, done(['list 10 0 0 0', 'text 13 0 2 16 0 1 0'])), 'FIR_TYPE'
    branch = module(8, shapes, ['list 10 0 0 0', 'jump 0 0 1 1 1 0'])
    branch = branch.replace('function 1 0 0 1\n', 'function 1 0 0 2\n').replace(
        'end\n', 'block 1 4 2\nconst 1 0 1 0 0\nreturn 0 0 0 1 1\nend\n')
    yield 'branch-legacy-parameter', branch, 'FIR_BRANCH'
    call = module(8, shapes, ['list 10 0 0 0', 'call 1 0 1 1 1 0', 'return 0 0 0 1 1'])
    call = call.replace('functions 1\n', 'functions 2\n').replace(
        'end\n', 'function 1 1 4 0 1\nblock 1 4 2\nconst 1 0 1 0 0\nreturn 0 0 0 1 1\nend\n')
    yield 'call-legacy-parameter', call, 'FIR_TYPE'
    yield 'future-edition', module(999, shapes, empty), 'FIR_SYNTAX'


def run(argv, work, timeout=300):
    home = work / 'home'
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HOME=str(home), SHELL='/bin/sh',
               WOLF_STD=str(ROOT / '.wolf-bin/std'), WOLF_RT_LIB=str(ROOT / '.wolf-bin/libwolf_rt.a'))
    return subprocess.run(list(map(str, argv)), cwd=work, env=env, capture_output=True, timeout=timeout)


def fact(ok, name, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + (' ' + detail if detail else ''), flush=True)
    return int(not ok)


def execute_fir(compiler, engine, source, work):
    if engine == 'interpreter':
        report = work / 'outcome'
        if report.exists():
            report.unlink()
        p = run([compiler, 'interpret', source, '--steps', '20000000', '--bytes', str(64 << 20), '--report', report], work)
        outcome = report.read_text() if report.is_file() else None
    else:
        program = work / 'program'
        p = run([compiler, 'link', source, '-o', program], work)
        if p.returncode:
            return p, None
        p = run([program], work)
        outcome = 'exit ' + str(p.returncode) + '\n'
    return p, outcome


def validate_record_counts(text):
    lines = text.splitlines()
    functions = [i for i, line in enumerate(lines) if line.startswith('function ')]
    wanted = int(next(line.split()[1] for line in lines if line.startswith('functions ')))
    assert len(functions) == wanted and lines[-1] == 'end'
    for position, start in enumerate(functions):
        end = functions[position + 1] if position + 1 < len(functions) else len(lines) - 1
        header = lines[start].split()
        at = 3 + int(header[2])
        at += 1 + int(header[at])
        assert len(header) == at + 1
        blocks = [i for i in range(start + 1, end) if lines[i].startswith('block ')]
        assert len(blocks) == int(header[at])
        for index, block in enumerate(blocks):
            finish = blocks[index + 1] if index + 1 < len(blocks) else end
            words = lines[block].split()
            assert len(words) == 3 + int(words[1])
            assert finish - block - 1 == int(words[-1])
            for line in lines[block + 1:finish]:
                words = line.split()
                ndata = int(words[3])
                nuses = int(words[4 + ndata])
                assert len(words) == 5 + ndata + nuses


def validate_rejections(rows):
    contract = json.loads((ROOT / 'tests/memory/byte-schema-rejections.json').read_text())['rows']
    assert len(rows) == len(contract) == 30 and len({name for name, _, _ in rows}) == 30
    assert {name: error for name, _, error in rows} == contract, 'rejection table changed or answer corrupted'


def format_rows(compiler, out):
    failed = 0
    work = out / 'format'
    work.mkdir(parents=True, exist_ok=True)
    old = work / 'edition7-bytes.fir'
    old.write_text(module(7, ['bytes 1 1'], ['const 1 0 1 0 0', 'return 0 0 0 1 0']))
    dest = work / 'preserved.fir'
    dest.write_text('preserve me\n')
    p = run([compiler, 'fir', old, '-o', dest], work)
    ok = p.returncode == 2 and b'FIR_SYNTAX a bytes shape needs edition 8' in p.stderr \
        and dest.read_text() == 'preserve me\n'
    failed += fact(ok, 'byte-edition7-bytes-shape', 'exit=' + str(p.returncode))
    plain = work / 'edition8-no-bytes.fir'
    plain.write_text(minimal(8))
    p = run([compiler, 'fir', plain, '-o', dest], work)
    failed += fact(p.returncode == 0 and dest.read_text() == minimal(1),
                   'byte-edition8-no-bytes-minimal', 'exit=' + str(p.returncode))
    packed = work / 'edition8-values.fir'
    text, _ = packed_values()
    packed.write_text(text)
    p = run([compiler, 'fir', packed, '-o', dest], work)
    canonical = dest.read_text() if p.returncode == 0 else ''
    if p.returncode == 0:
        again = work / 'again.fir'
        q = run([compiler, 'fir', dest, '-o', again], work)
        ok = q.returncode == 0 and again.read_text() == canonical and canonical.startswith('fir 8\n')
    else:
        ok = False
    failed += fact(ok, 'byte-edition8-fixed-point', 'exit=' + str(p.returncode))
    cases = list(malformed_rows())
    validate_rejections(cases)
    for name, text, error in cases:
        source = work / ('reject-' + name + '.fir')
        source.write_text(text)
        dest.write_text('preserve me\n')
        p = run([compiler, 'fir', source, '-o', dest], work)
        failed += fact(p.returncode == 2 and error.encode() in p.stderr and dest.read_text() == 'preserve me\n',
                       'byte-schema-reject-' + name, 'expected=' + error + ' exit=' + str(p.returncode))
    for edition in range(1, 8):
        source = work / ('legacy-' + str(edition) + '.fir')
        source.write_text(minimal(edition))
        p = run([compiler, 'fir', source, '-o', dest], work)
        failed += fact(p.returncode == 0 and dest.read_text() == minimal(1),
                       'byte-legacy-minimal-' + str(edition), 'exit=' + str(p.returncode))
    return failed


def capability_matches(record, gap):
    return gap['parity_credit'] == 0 and record.get('impl_version') == gap['pinned_version'] \
        and all(key in record and record[key] == value for key, value in gap['answer'].items())


def reference_cases(out):
    gaps = json.loads((ROOT / 'tests/memory/byte-reference-gaps.json').read_text())['gaps']
    failures = 0
    for name, text, expected in source_cases():
        work = out / 'reference' / name
        work.mkdir(parents=True, exist_ok=True)
        source = work / 'main.lu'
        source.write_text(text)
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', source], work)
        lupin = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', source], work)
        try:
            record = json.loads(lupin.stdout)
        except ValueError:
            record = {}
        native_ok = native.returncode == 0 and native.stdout.decode(errors='replace') == expected
        if name in gaps:
            lupin_ok = lupin.returncode == 0 and capability_matches(record, gaps[name])
            detail = 'native execution; interpreter capability ' + gaps[name]['issue'] + '; no interpreter parity credit'
        else:
            lupin_ok = lupin.returncode == 0 and record.get('verdict') == 'exit(0)' and record.get('stdout_inline') == expected
            detail = 'both oracles execute'
        ok = native_ok and lupin_ok
        failures += fact(ok, 'byte-reference-' + name,
                         detail if ok else 'native=' + str(native.returncode)
                         + ' lupin=' + str(lupin.returncode) + ' stderr=' + repr(native.stderr[:240])
                         + ' record=' + repr(record))
    return failures


def source_cases():
    return SOURCES + [('ledger', (ROOT / '.wolf-bin/reference/corpus/memory/byte_list_ledger.lu').read_text(), LEDGER)]


def check(compiler, engine, out, smoke=False, fir_only=False):
    failures = format_rows(compiler, out)
    fixtures = [('zero-extension', *packed_values())]
    if not smoke:
        fixtures += [('warm-get', *warm_get()), ('warm-options', *warm_options()),
                     ('full-needle-scans', *packed_scans())]
    for name, text, expected in fixtures:
        validate_record_counts(text)
        work = out / ('fir-' + name)
        work.mkdir(parents=True, exist_ok=True)
        source = work / 'main.fir'
        source.write_text(text)
        p, outcome = execute_fir(compiler, engine, source, work)
        ok = p.returncode == 0 and outcome == 'exit 0\n' and p.stdout.decode(errors='replace') == expected
        failures += fact(ok, 'byte-fir-' + name + '-' + engine,
                         'exit=' + str(p.returncode) + ' outcome=' + repr(outcome)
                         + ('' if ok else ' stdout=' + repr(p.stdout[:240]) + ' stderr=' + repr(p.stderr[:180])))
    if fir_only:
        print('INFO byte-list-scope FIR fixtures only', flush=True)
        return failures
    for name, text, expected in source_cases():
        if smoke and name not in ('values', 'outer-copy-width'):
            continue
        work = out / name
        work.mkdir(parents=True, exist_ok=True)
        source = work / 'main.lu'
        source.write_text(text)
        emitted = run([compiler, '--emit=fir', source], work)
        packed = emitted.returncode == 0 and b'\nbytes 1 1\n' in emitted.stdout
        failures += fact(packed, 'byte-source-shape-' + name + '-' + engine,
                         'emit=' + str(emitted.returncode))
        if emitted.returncode:
            failures += fact(False, 'byte-source-' + name + '-' + engine,
                             'emit refused: ' + repr(emitted.stderr[:240]))
            continue
        if engine == 'native' and name == 'outer-copy-width':
            assembly = run([compiler, '--emit=asm', source], work)
            lines = assembly.stdout.decode(errors='replace').splitlines()
            calls = [i for i, line in enumerate(lines) if line.strip() == 'call __wolf_rt_list32_new']
            # This source makes byte lists only. Their own FIR8 storage contract,
            # not a cross-oracle ledger ratio, requires each allocation to use1.
            width_ok = assembly.returncode == 0 and bool(calls) \
                and all(i > 0 and lines[i - 1].strip() == 'movq $1, %rdi' for i in calls)
            failures += fact(width_ok, 'byte-native-allocation-outer-copy', 'allocation_sites=' + str(len(calls)))
        fir = work / 'main.fir'
        fir.write_bytes(emitted.stdout)
        p, outcome = execute_fir(compiler, engine, fir, work)
        ok = p.returncode == 0 and outcome == 'exit 0\n' and p.stdout.decode(errors='replace') == expected
        failures += fact(ok, 'byte-source-' + name + '-' + engine,
                         'exit=' + str(p.returncode) + ' outcome=' + repr(outcome)
                         + ('' if ok else ' stdout=' + repr(p.stdout[:240]) + ' stderr=' + repr(p.stderr[:160])))
    return failures


def api_cases(out):
    package = out / 'package'
    package.mkdir(parents=True, exist_ok=True)
    for name in ('fir', 'host', 'sem', 'interp', 'x86'):
        shutil.copytree(ROOT / 'src' / name, package / name, dirs_exist_ok=True)
    source = package / 'main.lu'
    shutil.copyfile(ROOT / 'tests/backend/byte_api.lu', source)
    binary = package / 'consumer'
    built = run([ROOT / '.wolf-bin/wolf', 'build', '--no-cache', '--deny-warnings', source, '-o', binary], out)
    if built.returncode:
        return fact(False, 'byte-api-build', 'exit=' + str(built.returncode) + ' stderr=' + repr(built.stderr[:400]))
    result = run([binary], out)
    return fact(result.returncode == 0 and result.stdout == b'byte api: ok 21 rejected\n' and result.stderr == b'',
                'byte-api-verify-format-emit-interpret-budgets',
                'exit=' + str(result.returncode) + ' stdout=' + repr(result.stdout) + ' stderr=' + repr(result.stderr[:240]))


def selftest():
    text, expected = packed_values()
    lines = text.splitlines()
    block = next(x for x in lines if x.startswith('block '))
    assert int(block.split()[2]) == len(lines) - lines.index(block) - 2
    assert expected == '0\n127\n128\n255\n255\n0\n255\n'
    assert minimal(1).startswith('fir 1\n') and 'structs 0\n' in minimal(1)
    assert minimal(8).startswith('fir 8\n') and 'shapes 0\n' in minimal(8)
    assert {name for name, _, _ in SOURCES} == {'byte-adapter', 'enum-copy', 'values', 'copy-slice', 'options-reset', 'materialized-text', 'outer-copy-width'}
    cases = list(malformed_rows())
    validate_rejections(cases)
    for _, fixture, _ in cases:
        validate_record_counts(fixture)
    for fixture, _ in (packed_values(), warm_get(), warm_options(), packed_scans()):
        validate_record_counts(fixture)
    wrong = list(cases)
    name, text, _ = wrong[0]
    wrong[0] = (name, text, 'FIR_SYNTAX')
    for name, changed in [('missing', cases[:-1]), ('duplicate', cases + cases[:1]), ('wrong-answer', wrong)]:
        try:
            validate_rejections(changed)
        except AssertionError:
            print('PASS byte-schema-detector-rejects-' + name, flush=True)
        else:
            raise AssertionError('schema detector accepted ' + name)
    gaps = json.loads((ROOT / 'tests/memory/byte-reference-gaps.json').read_text())['gaps']
    assert set(gaps) == {'byte-adapter'} and gaps['byte-adapter']['issue'] == 'wolf-interp#392'
    gap = gaps['byte-adapter']
    observed = dict(gap['answer'], impl_version=gap['pinned_version'])
    assert capability_matches(observed, gap)
    fixed = dict(observed, verdict='exit(0)', stdout_inline='128\n')
    assert not capability_matches(fixed, gap), 'closed capability gap must turn red'
    altered = dict(observed, **{'x-unsupported': 'different unsupported reason'})
    assert not capability_matches(altered, gap)
    missing = dict(observed)
    del missing['stdout_sha256']
    assert not capability_matches(missing, gap)
    print('PASS byte-capability-gap-detector-controls', flush=True)
    print('PASS byte-list-fixture-selftest', flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['selftest', 'reference', 'check', 'api', 'schema'])
    parser.add_argument('--compiler', type=Path)
    parser.add_argument('--engine', choices=['interpreter', 'native'])
    parser.add_argument('--out', type=Path)
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--fir-only', action='store_true')
    a = parser.parse_args()
    if a.mode == 'selftest':
        return selftest()
    if not a.out:
        parser.error('--out required')
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if a.mode == 'api':
        failed = api_cases(out)
    elif a.mode == 'schema':
        if not a.compiler:
            parser.error('schema requires --compiler')
        failed = format_rows(a.compiler.resolve(), out)
    elif a.mode == 'reference':
        failed = reference_cases(out)
    else:
        if not a.compiler or not a.engine:
            parser.error('check requires --compiler and --engine')
        if a.engine == 'native' and sys.platform != 'linux':
            parser.error('native execution requires Linux; not a skip')
        failed = check(a.compiler.resolve(), a.engine, out, a.smoke, a.fir_only)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
