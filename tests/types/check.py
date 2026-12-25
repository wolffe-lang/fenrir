#!/usr/bin/env python3
"""Typed-tree rows: run --emit=typed, validate its tables against the AST,
and apply each row's checks. Scratch is caller-owned."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rows as data  # noqa: E402

EXPRESSIONS = {'Literal', 'String', 'Group', 'Prefix', 'Binary', 'Cast', 'Call', 'StructLiteral', 'Member', 'If',
               'Block', 'Loop', 'Jump', 'Text', 'Interpolation', 'Binder', 'Assignment', 'Tail', 'Statement'}
NODE = re.compile(r'^node (\d+) (\S+) (-?\d+) (-?\d+) (-?\d+) (\S+)$')
TYPE = re.compile(r'^type (\d+) (\S+) (-?\d+) (-?\d+) (\d+)((?: -?\d+)*)$')
DECL = re.compile(r'^decl (\d+) (\S+) "((?:[^"\\]|\\.)*)" (-?\d+) (-?\d+) (-?\d+) (-?\d+) (\d+)$')
TAG = re.compile(r'tag (\d+) "((?:[^"\\]|\\.)*)" (\d+)((?: -?\d+)*)')
TEXT = re.compile(r'^text (\d+) "((?:[^"\\]|\\.)*)"$')
ESCAPES = {'\\': '\\', '"': '"', 'n': '\n', 'r': '\r', 't': '\t', '0': '\0'}


def unescape(s):
    return re.sub(r'\\(.)', lambda m: ESCAPES[m.group(1)], s)


def run(binary, mode, path, timeout=20):
    return subprocess.run([str(binary), '--emit=' + mode, str(path)], capture_output=True, timeout=timeout)


def ast(output):
    nodes = []
    for line in output.decode().splitlines():
        if line.startswith('node '):
            b = line.split()
            nodes.append(dict(kind=b[2], first=int(b[4]), next=int(b[6]), line=int(b[9]), col=int(b[10]),
                              start=int(b[7]), end=int(b[8])))
    return nodes


def typed(output):
    lines = output.decode().splitlines()
    header = re.fullmatch(r'typed/1 "(.*)" root=(\d+) nodes=(\d+)', lines[0])
    assert header, 'typed-header'
    t = dict(types=[], decls=[], texts=[], nodes=[], tags=[], count=int(header.group(3)))
    for line in lines[1:]:
        if m := TYPE.fullmatch(line):
            assert int(m.group(1)) == len(t['types']), 'type-ids'
            params = [int(x) for x in m.group(6).split()]
            assert len(params) == int(m.group(5)) or m.group(2) != 'fn', 'fn-params'
            t['types'].append(dict(kind=m.group(2), decl=int(m.group(3)), inner=int(m.group(4)), params=params))
        elif m := DECL.fullmatch(line):
            assert int(m.group(1)) == len(t['decls']), 'decl-ids'
            t['decls'].append(dict(kind=m.group(2), name=unescape(m.group(3)), node=int(m.group(4)), ty=int(m.group(5)),
                                   owner=int(m.group(6)), index=int(m.group(7)), count=int(m.group(8))))
        elif m := TAG.fullmatch(line):
            assert int(m.group(1)) == len(t['tags']), 'tag-ids'
            payload = [int(x) for x in m.group(4).split()]
            assert len(payload) == int(m.group(3)), 'tag-payload'
            t['tags'].append(dict(name=unescape(m.group(2)), payload=payload))
        elif m := TEXT.fullmatch(line):
            assert int(m.group(1)) == len(t['texts']), 'text-ids'
            t['texts'].append(unescape(m.group(2)))
        elif m := NODE.fullmatch(line):
            assert int(m.group(1)) == len(t['nodes']), 'node-ids'
            t['nodes'].append(dict(kind=m.group(2), ty=int(m.group(3)), decl=int(m.group(4)), site=int(m.group(5)),
                                   value=m.group(6)))
        else:
            raise AssertionError('unknown-record: ' + line[:60])
    return t


def type_name(t, ty):
    if ty < 0:
        return '-'
    e = t['types'][ty]
    if e['kind'] in ('struct', 'adapter'):
        return t['decls'][e['decl']]['name']
    if e['kind'] == 'result':
        if e['params']:
            return type_name(t, e['inner']) + ' ! {' + ', '.join(t['tags'][g]['name'] for g in e['params']) + '}'
        return '!' + type_name(t, e['inner'])
    if e['kind'] == 'row':
        return '{' + ', '.join(t['tags'][g]['name'] for g in e['params']) + '}'
    if e['kind'] == 'list':
        return 'List[' + type_name(t, e['inner']) + ']'
    if e['kind'] == 'map':
        return 'Map[' + ', '.join(type_name(t, x) for x in e['params']) + ']'
    if e['kind'] == 'tuple':
        return '(' + ', '.join(type_name(t, x) for x in e['params']) + ')'
    return e['kind']


def invariants(nodes, t, text=b''):
    """The facts docs/TYPED.md promises consumers after a successful check."""
    # A method call's callee `Member` is untyped, as a call's callee name is;
    # `List` and `Map` heads and tag names name no declaration.
    callees = {n['first'] for n in nodes if n['kind'] == 'Call'}
    undeclared = {b'List', b'Map', b'wrapping'} | {g['name'].encode() for g in t['tags']}
    assert t['count'] == len(nodes) == len(t['nodes']), 'node-count'
    ntypes, ndecls = len(t['types']), len(t['decls'])
    fixed = ['unit', 'int', 'bool', 'str', 'never', 'i32', 'i64', 'u8', 'u64', 'uint', 'char', 'byte',
             'i8', 'i16', 'u16', 'u32']
    assert [e['kind'] for e in t['types'][:len(fixed)]] == fixed, 'fixed-types'
    prelude = ['print', 'assert', 'bool', 'str', 'int', 'uint', 'i32', 'i64', 'u8', 'u64', 'char', 'byte',
               'i8', 'i16', 'u16', 'u32', 'wrapping', 'str_from_utf8', 'print_raw', 'eprint', 'eprint_raw',
               'bytes_find', 'bytes_count', 'min', 'never', 'f64', 'region_bytes', 'live_region_bytes',
               'env_args', 'fs_read_text', 'fs_read_bytes', 'fs_read_dir',
               'env_get', 'env_set', 'fs_open', 'fs_read_chunk', 'fs_close', 'fs_create', 'fs_write_bytes',
               'fs_create_dir', 'fs_remove', 'fs_remove_dir', 'fs_rename', 'os_spawn_fds', 'os_wait_status']
    assert [d['name'] for d in t['decls'][:len(prelude)]] == prelude, 'fixed-decls'
    keys = set()
    for i, e in enumerate(t['types']):
        key = (e['kind'], e['decl'], e['inner'], tuple(e['params']))
        assert key not in keys, 'types-not-interned'
        keys.add(key)
        # A result's or row's params are its tag ids; every other kind's are type ids.
        refs = len(t['tags']) if e['kind'] in ('result', 'row') else ntypes
        assert all(0 <= p < refs for p in e['params']) and -1 <= e['inner'] < ntypes, 'type-refs'
    starts = []
    for i, d in enumerate(t['decls']):
        assert -1 <= d['ty'] < ntypes and -1 <= d['owner'] < ndecls, 'decl-refs'
        if i >= len(prelude):
            # A `region r { … }` block's binder is its `Name`.
            assert d['node'] >= 0 and nodes[d['node']]['kind'] in ('Function', 'Struct', 'TypeAlias', 'Field', 'Parameter',
                                                                   'Binder', 'ErrorAlias', 'NamePattern', 'Name'), 'decl-node'
            starts.append(nodes[d['node']]['start'])
            assert d['ty'] >= 0, 'decl-untyped'
        if d['kind'] in ('function', 'struct'):
            want = 'param' if d['kind'] == 'function' else 'field'
            for k in range(d['count']):
                p = t['decls'][i + 1 + k]
                assert p['kind'] == want and p['owner'] == i and p['index'] == k, 'members-contiguous'
    assert starts == sorted(starts), 'decls-in-source-order'
    for i, (a, n) in enumerate(zip(nodes, t['nodes'])):
        assert a['kind'] == n['kind'], 'node-kinds'
        assert -1 <= n['ty'] < ntypes and -1 <= n['decl'] < ndecls, 'node-refs'
        if n['site'] >= 0:
            assert nodes[n['site']]['kind'] in ('Statement', 'Tail'), 'site-kind'
            assert nodes[n['site']]['start'] <= a['start'], 'site-before'
        if a['kind'] in EXPRESSIONS and n['site'] >= 0 and not (a['kind'] == 'Member' and i in callees):
            assert n['ty'] >= 0, f'untyped-expression {i} {a["kind"]}'
        if a['kind'] == 'Name' and n['site'] >= 0 and text[a['start']:a['end']] not in undeclared:
            assert n['decl'] >= 0, f'unresolved-name {i}'


def find(nodes, kind, line, col):
    # Nested nodes of one kind can share a start (`a < b && c`): the
    # outermost, the longest span, is the one a check names.
    hits = [i for i, n in enumerate(nodes) if n['kind'] == kind and n['line'] == line and n['col'] == col]
    assert hits, f'no {kind} at {line}:{col}'
    return max(hits, key=lambda i: nodes[i]['end'])


def apply(check, nodes, t):
    form = check[0]
    if form == 'prelude-signature':
        name, parameters, result = check[1:]
        declarations = [d for d in t['decls'] if d['name'] == name and d['kind'] == 'prelude-fn']
        assert len(declarations) == 1, f'prelude {name} declaration is not unique'
        declaration = declarations[0]
        assert declaration['node'] == -1, f'prelude {name} has a source node'
        ty = declaration['ty']
        assert 0 <= ty < len(t['types']), f'prelude {name} has no declared signature: {ty}'
        signature = t['types'][ty]
        assert signature['kind'] == 'fn', f'prelude {name} is not a function type'
        got = ([type_name(t, p) for p in signature['params']], type_name(t, signature['inner']))
        assert got == (parameters, result), f'prelude {name} signature is {got}, wanted {(parameters, result)}'
        return
    if form == 'text':
        assert check[1] in t['texts'], f'text {check[1]!r} not in {t["texts"]}'
        return
    i = find(nodes, check[1], check[2], check[3])
    n = t['nodes'][i]
    if form == 'type':
        got = type_name(t, n['ty'])
        assert got == check[4], f'type at {check[2]}:{check[3]} is {got}, wanted {check[4]}'
    elif form == 'value':
        assert n['value'] == str(check[4]), f'value at {check[2]}:{check[3]} is {n["value"]}, wanted {check[4]}'
    elif form == 'decl':
        d = t['decls'][n['decl']] if n['decl'] >= 0 else None
        assert d and d['kind'] == check[4], f'decl at {check[2]}:{check[3]} is {d}'
        if d['node'] >= 0:
            where = (nodes[d['node']]['line'], nodes[d['node']]['col'])
            assert where == (check[5], check[6]), f'decl node at {where}, wanted {check[5]}:{check[6]}'
    elif form == 'site':
        s = n['site']
        where = (nodes[s]['line'], nodes[s]['col']) if s >= 0 else None
        assert where == (check[4], check[5]), f'site at {where}, wanted {check[4]}:{check[5]}'
    else:
        raise AssertionError('unknown check form ' + form)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('binary', type=Path)
    p.add_argument('--work', required=True, type=Path)
    p.add_argument('--only')
    a = p.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)
    failures = 0
    for row in data.ROWS:
        if a.only and row['name'] != a.only:
            continue
        # Each row is its own one-file directory: a directory is a module.
        (a.work / row['name']).mkdir(exist_ok=True)
        source = a.work / row['name'] / 'row.lu'
        source.write_text(row['source'])
        for name, text in row.get('siblings', {}).items():
            (a.work / row['name'] / name).write_text(text)
        try:
            r = run(a.binary, 'typed', source)
            text = r.stderr.decode('utf-8', errors='replace')
            problems = []
            if r.returncode != row['exit'] and 'closes' in row:
                problems.append(f'the named difference closed: fenrir answers exit={r.returncode} where the reference '
                                f'answers {row["differs"]}; drop it from tests/types/memory-differences.json and pin the '
                                f'shared refusal')
            elif r.returncode != row['exit']:
                problems.append(f'exit={r.returncode} wanted {row["exit"]}')
            if 'code' in row and f'error[{row["code"]}]' not in text:
                problems.append(f'code {row["code"]} missing')
            if 'location' in row:
                ln, col = row['location']
                if f'{source}:{ln}:{col}: error[' not in text:
                    problems.append(f'location {ln}:{col} missing')
            if r.returncode == 0 and not problems:
                again = run(a.binary, 'typed', source)
                if again.returncode != 0 or again.stdout != r.stdout:
                    problems.append('typed view not byte-identical across runs')
                t = typed(r.stdout)
                if row.get('joined'):
                    # A module of several files (fenrir#44): the typed view keys the arena of the module's files
                    # parsed as one unit, which `--emit=ast FILE` (one file) does not print. So only the typed
                    # view's own declarations are checked.
                    names = {d['name'] for d in t['decls']}
                    missing = [name for name in row.get('decls', []) if name not in names]
                    if missing:
                        problems.append(f'declarations missing from the typed view: {missing}')
                else:
                    nodes = ast(run(a.binary, 'ast', source).stdout)
                    invariants(nodes, t, source.read_bytes())
                    for check in row.get('checks', []):
                        apply(check, nodes, t)
            if problems:
                raise AssertionError('; '.join(problems) + ' | ' + text[:300])
            print('PASS ' + row['name'], flush=True)
        except (AssertionError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
            print('FAIL ' + row['name'] + ' ' + str(exc), flush=True)
            failures += 1
    print(f'typed rows: {len(data.ROWS)} rows, {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
