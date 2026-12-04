#!/usr/bin/env -S python3 -I
"""The own-value change (fenrir#31) moves emitted text only where it was predicted to.

`capture` seals, for every core row of the census, the digest of the assembly and of the
FIR text the compiler before the change writes. `check` emits both again with the
compiler under test. A row named in `tests/backend/own-value-changes.json`, a list
committed before any source change and never edited after it, must differ from its seal
in assembly or FIR text; every other row must equal its seal byte for byte. So a `for`
binding, a match arm binding or a list read that only reads emits nothing new, and the
rows that do change are exactly the ones read in advance as needing a copy.

A later stage that moves emission on purpose gets its own dated pair, captured with the
compiler at its base and committed before its source change, and never edits an earlier
pair. Its check holds its own list exact against its own seal; an earlier seal's check
reads the later list with `--also-allowed`, taking only the rows that seal holds.
A listed row may also carry its FIR digest at the base, its opcode counts there and the
change it predicts in them (`fir_sha256`, `opcodes`, `change`), and the `call` count of each
function before the copy helpers with the change in those (`calls_by_function`,
`calls_change`). Then it passes only if the digest is its seal's, it moved, its opcode
counts are exactly the base counts with the change, and each of those functions holds
exactly its base calls with its change. So an instruction added, a removal undone, or a
call moved to another function is red even on a row allowed to move.
Stage 9 (plain arguments passed as they are) is `own-value-stage9-baseline.json` and
`own-value-stage9-changes.json`, over every core row of the census at its base.

  own_value_delta.py capture --compiler OLD --compiler-head SHA --out BASELINE.json [--scope TEXT]
  own_value_delta.py check --compiler NEW [--baseline ...] [--changes ...] [--also-allowed LIST ...]
  own_value_delta.py selftest
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / 'tests/backend/own-value-baseline.json'
CHANGES = ROOT / 'tests/backend/own-value-changes.json'
CENSUS = ROOT / 'tests/types/census.json'
PREFIX = Path('.wolf-bin/reference')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def emit(compiler, mode, source):
    env = dict(os.environ, SHELL='/bin/sh')
    p = subprocess.run([str(compiler), '--emit=' + mode, str(source)], cwd=ROOT, env=env,
                       capture_output=True, timeout=300)
    if p.returncode:
        raise RuntimeError(f'emission failed: {source} mode={mode} exit={p.returncode}')
    return p.stdout


def core_rows(census):
    table = json.loads(Path(census).read_text())
    return sorted(r['file'] for r in table['rows'] if r['cls'] == 'core')


SCOPE = 'every core row before fenrir#31: assembly and FIR text of the compiler before the change'


def capture(compiler, compiler_head, census, out, scope=SCOPE):
    assert not out.exists(), 'never overwrite a sealed capture'
    sealed = []
    for name in core_rows(census):
        source = PREFIX / name
        asm = emit(compiler, 'asm', source)
        assert asm == emit(compiler, 'asm', source), 'nondeterministic baseline assembly: ' + name
        sealed.append(dict(file=name, source_sha256=digest((ROOT / source).read_bytes()),
                           asm_sha256=digest(asm), fir_sha256=digest(emit(compiler, 'fir', source))))
        print('PASS own-value-capture ' + name, flush=True)
    out.write_text(json.dumps(dict(
        format=1, scope=scope,
        baseline_compiler_sha256=digest(Path(compiler).read_bytes()), baseline_compiler_head=compiler_head,
        source_argument_prefix=str(PREFIX) + '/', rows=sealed), indent=1, sort_keys=True) + '\n')
    print(f'PASS own-value-capture rows={len(sealed)}', flush=True)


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


def calls_by_function(fir, k):
    """The `call` count of each of the first k functions (the entry wrapper and the user functions, before any copy
    helper); None when the FIR has fewer."""
    lines, i, counts = fir.decode().splitlines(), 0, []
    while i < len(lines):
        head = lines[i].split()
        i += 1
        if head and head[0] == 'function':
            counts.append(0)
        elif head and head[0] == 'block':
            n = int(head[-1])
            counts[-1] += sum(1 for line in lines[i:i + n] if line.split()[0] == 'call')
            i += n
    return counts[:k] if len(counts) >= k else None


def predicted(record):
    """The opcode counts a listed row's record predicts: its base counts with its change."""
    want = dict(record['opcodes'])
    for op, delta in record['change'].items():
        want[op] = want.get(op, 0) + delta
    return {op: n for op, n in want.items() if n}


def judge(row, allowed, asm, asm_again, fir, source_bytes):
    """The problems of one row, given what the compiler under test emitted. `allowed` maps each listed row to its
    record, or to None when only its membership is read."""
    problems = []
    if digest(source_bytes) != row['source_sha256']:
        problems.append('source changed')
    if asm != asm_again:
        problems.append('nondeterministic assembly')
    moved = digest(asm) != row['asm_sha256'] or digest(fir) != row['fir_sha256']
    if row['file'] in allowed and not moved:
        problems.append('listed as changing, but emits what it emitted before')
    if row['file'] not in allowed and moved:
        problems.append('not listed, but its ' + ('assembly' if digest(asm) != row['asm_sha256'] else 'FIR text')
                        + ' changed')
    record = allowed.get(row['file']) if row['file'] in allowed else None
    if record and 'opcodes' in record:
        if record['fir_sha256'] != row['fir_sha256']:
            problems.append('its record does not start from the seal (its base digest differs)')
        want, got = predicted(record), opcodes(fir)
        if got != want:
            off = {op: got.get(op, 0) - want.get(op, 0) for op in sorted(set(got) | set(want)) if got.get(op, 0) != want.get(op, 0)}
            problems.append(f'opcode counts differ from the base with its change {record["change"]} by {off}')
        if 'calls_by_function' in record:
            base = record['calls_by_function']
            want = [n + record['calls_change'].get(str(i), 0) for i, n in enumerate(base)]
            got = calls_by_function(fir, len(base))
            if got != want:
                off = 'fewer functions' if got is None else {i: got[i] - want[i] for i in range(len(want)) if got[i] != want[i]}
                problems.append(f'calls by function differ from the base with its change {record["calls_change"]} by {off}')
    return problems, moved


def load_changes(path):
    listed = json.loads(Path(path).read_text())
    rows = listed['rows']
    assert all(r.get('file', '').startswith('corpus/') and r.get('why') for r in rows), 'every listed row names its reason'
    names = [r['file'] for r in rows]
    assert len(names) == len(set(names)), 'a row is listed twice'
    return {r['file']: (r if 'opcodes' in r else None) for r in rows}


def further(later, held):
    """The rows of a later stage's list that an earlier seal takes as allowed: only those it holds."""
    return set(later) & set(held)


def check(compiler, baseline, changes, also=()):
    sealed = json.loads(Path(baseline).read_text())
    allowed = load_changes(changes)
    held = {r['file'] for r in sealed['rows']}
    unknown = set(allowed) - held
    failed, moved_count = [], 0
    if unknown:
        failed.append('listed rows outside the seal: ' + ', '.join(sorted(unknown)))
        print('FAIL own-value-delta ' + failed[-1], flush=True)
    for later in also:
        # A later stage's list allows further changes, but only of the rows this seal holds.
        taken = further(load_changes(later), held)  # membership only: the later stage's own check reads its records
        print(f'PASS own-value-delta also-allowed {Path(later).name}: {len(taken)} of its rows are held by this seal',
              flush=True)
        for name in taken:
            # The later stage's own exact check now owns its delta; do not keep imposing an earlier opcode record.
            allowed[name] = None
    for row in sealed['rows']:
        source = PREFIX / row['file']
        asm = emit(compiler, 'asm', source)
        problems, moved = judge(row, allowed, asm, emit(compiler, 'asm', source), emit(compiler, 'fir', source),
                                (ROOT / source).read_bytes())
        moved_count += moved
        if problems:
            failed.append(row['file'])
        print(('FAIL ' if problems else 'PASS ') + 'own-value-row ' + row['file'] + (' changed' if moved else '')
              + ('' if not problems else ': ' + '; '.join(problems)), flush=True)
    print(('PASS' if not failed else 'FAIL') + f' own-value-delta rows={len(sealed["rows"])} listed={len(allowed)} '
          f'changed={moved_count} failed={len(failed)}', flush=True)
    return int(bool(failed))


def selftest():
    row = dict(file='corpus/a.lu', source_sha256=digest(b'src'), asm_sha256=digest(b'asm'), fir_sha256=digest(b'fir'))
    cases = {
        'unlisted-unchanged-passes': (set(), b'asm', b'fir', False),
        'unlisted-asm-change-fails': (set(), b'asm2', b'fir', True),
        'unlisted-fir-change-fails': (set(), b'asm', b'fir2', True),
        'listed-change-passes': ({'corpus/a.lu'}, b'asm2', b'fir', False),
        'listed-unchanged-fails': ({'corpus/a.lu'}, b'asm', b'fir', True),
    }
    for label, (allowed, asm, fir, red) in cases.items():
        problems, _ = judge(row, dict.fromkeys(allowed), asm, asm, fir, b'src')
        assert bool(problems) == red, label
        print('PASS own-value-selftest-' + label, flush=True)
    problems, _ = judge(row, {}, b'asm', b'asm', b'fir', b'other')
    assert problems == ['source changed'], problems
    print('PASS own-value-selftest-source-change-fails', flush=True)
    problems, _ = judge(row, {}, b'asm', b'asm-again', b'fir', b'src')
    assert 'nondeterministic assembly' in problems
    print('PASS own-value-selftest-nondeterminism-fails', flush=True)
    assert further({'corpus/a.lu', 'corpus/new.lu'}, {'corpus/a.lu', 'corpus/b.lu'}) == {'corpus/a.lu'}
    print('PASS own-value-selftest-later-list-takes-only-held-rows', flush=True)
    base = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 3\nconst 1 0 1 7 0\ncall 4 0 1 1 1 0\nreturn 0 0 0 0\nend\n'
    gone = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 2\nconst 1 0 1 7 0\nreturn 0 0 0 0\nend\n'
    moved = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 3\ncall 4 0 1 1 0\nconst 1 0 1 7 0\nreturn 0 0 0 0\nend\n'
    assert opcodes(base) == {'const': 1, 'call': 1, 'return': 1}
    record = dict(file='corpus/a.lu', fir_sha256=digest(base), opcodes=opcodes(base), change={'call': -1})
    two = b'fir 1\nfunctions 2\nfunction 0 0 0 1\nblock 0 2\ncall 4 0 1 1 0\nreturn 0 0 0 0\nfunction 0 0 0 1\nblock 0 1\nreturn 0 0 0 0\nend\n'
    there = b'fir 1\nfunctions 2\nfunction 0 0 0 1\nblock 0 1\nreturn 0 0 0 0\nfunction 0 0 0 1\nblock 0 2\ncall 4 0 1 1 0\nreturn 0 0 0 0\nend\n'
    moved_call = dict(file='corpus/a.lu', fir_sha256=digest(two), opcodes=opcodes(two), change={},
                      calls_by_function=calls_by_function(two, 2), calls_change={'0': -1, '1': 1})
    assert calls_by_function(two, 2) == [1, 0] and calls_by_function(there, 2) == [0, 1]
    counted = {
        'record-change-made-passes': (record, gone, False),
        'record-change-undone-fails': (record, base, True),
        'record-call-added-elsewhere-fails': (record, moved, True),
        'record-off-the-seal-fails': (dict(record, fir_sha256=digest(b'other')), gone, True),
    }
    counted['record-call-moved-as-predicted-passes'] = (moved_call, there, False)
    counted['record-same-counts-call-not-moved-fails'] = (moved_call, two, True)
    for label, (rec, fir, red) in counted.items():
        seal = digest(two) if rec is moved_call else digest(base)  # the seal holds the base, whatever the record says
        problems, _ = judge(dict(row, fir_sha256=seal), {'corpus/a.lu': rec}, b'asm2', b'asm2', fir, b'src')
        assert bool(problems) == red, (label, problems)
        print('PASS own-value-selftest-' + label, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('capture', 'check', 'selftest'))
    parser.add_argument('--compiler', type=Path)
    parser.add_argument('--compiler-head')
    parser.add_argument('--census', type=Path, default=CENSUS)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--baseline', type=Path, default=BASELINE)
    parser.add_argument('--changes', type=Path, default=CHANGES)
    parser.add_argument('--also-allowed', type=Path, action='append', default=[])
    parser.add_argument('--scope', default=SCOPE)
    a = parser.parse_args()
    selftest()
    if a.mode == 'selftest':
        return 0
    if a.compiler is None or not a.compiler.is_file():
        print('FAIL own-value-delta: build the compiler first (not a skip)', flush=True)
        return 1
    if a.mode == 'capture':
        capture(a.compiler.resolve(), a.compiler_head, a.census, a.out.resolve(), a.scope)
        return 0
    return check(a.compiler.resolve(), a.baseline, a.changes, a.also_allowed)


if __name__ == '__main__':
    raise SystemExit(main())
