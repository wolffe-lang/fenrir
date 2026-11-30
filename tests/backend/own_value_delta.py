#!/usr/bin/env -S python3 -I
"""The own-value change (fenrir#31) moves emitted text only where it was predicted to.

`capture` seals, for every core row of the census, the digest of the assembly and of the
FIR text the compiler before the change writes. `check` emits both again with the
compiler under test. A row named in `tests/backend/own-value-changes.json`, a list
committed before any source change and never edited after it, must differ from its seal
in assembly or FIR text; every other row must equal its seal byte for byte. So a `for`
binding, a match arm binding or a list read that only reads emits nothing new, and the
rows that do change are exactly the ones read in advance as needing a copy.

  own_value_delta.py capture --compiler OLD --compiler-head SHA --out BASELINE.json
  own_value_delta.py check --compiler NEW [--baseline ...] [--changes ...]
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


def capture(compiler, compiler_head, census, out):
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
        format=1, scope='every core row before fenrir#31: assembly and FIR text of the compiler before the change',
        baseline_compiler_sha256=digest(Path(compiler).read_bytes()), baseline_compiler_head=compiler_head,
        source_argument_prefix=str(PREFIX) + '/', rows=sealed), indent=1, sort_keys=True) + '\n')
    print(f'PASS own-value-capture rows={len(sealed)}', flush=True)


def judge(row, allowed, asm, asm_again, fir, source_bytes):
    """The problems of one row, given what the compiler under test emitted."""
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
    return problems, moved


def load_changes(path):
    listed = json.loads(Path(path).read_text())
    rows = listed['rows']
    assert all(r.get('file', '').startswith('corpus/') and r.get('why') for r in rows), 'every listed row names its reason'
    names = [r['file'] for r in rows]
    assert len(names) == len(set(names)), 'a row is listed twice'
    return set(names)


def check(compiler, baseline, changes):
    sealed = json.loads(Path(baseline).read_text())
    allowed = load_changes(changes)
    unknown = allowed - {r['file'] for r in sealed['rows']}
    failed, moved_count = [], 0
    if unknown:
        failed.append('listed rows outside the seal: ' + ', '.join(sorted(unknown)))
        print('FAIL own-value-delta ' + failed[-1], flush=True)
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
        problems, _ = judge(row, allowed, asm, asm, fir, b'src')
        assert bool(problems) == red, label
        print('PASS own-value-selftest-' + label, flush=True)
    problems, _ = judge(row, set(), b'asm', b'asm', b'fir', b'other')
    assert problems == ['source changed'], problems
    print('PASS own-value-selftest-source-change-fails', flush=True)
    problems, _ = judge(row, set(), b'asm', b'asm-again', b'fir', b'src')
    assert 'nondeterministic assembly' in problems
    print('PASS own-value-selftest-nondeterminism-fails', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('capture', 'check', 'selftest'))
    parser.add_argument('--compiler', type=Path)
    parser.add_argument('--compiler-head')
    parser.add_argument('--census', type=Path, default=CENSUS)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--baseline', type=Path, default=BASELINE)
    parser.add_argument('--changes', type=Path, default=CHANGES)
    a = parser.parse_args()
    selftest()
    if a.mode == 'selftest':
        return 0
    if a.compiler is None or not a.compiler.is_file():
        print('FAIL own-value-delta: build the compiler first (not a skip)', flush=True)
        return 1
    if a.mode == 'capture':
        capture(a.compiler.resolve(), a.compiler_head, a.census, a.out.resolve())
        return 0
    return check(a.compiler.resolve(), a.baseline, a.changes)


if __name__ == '__main__':
    raise SystemExit(main())
