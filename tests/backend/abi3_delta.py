#!/usr/bin/env -S python3 -I
"""The wolf-abi-3 port changed only the list calls: names and the element-size argument.

`capture` seals, for every core row of the census before the port, the digest of the
assembly and of the FIR text the emitter before the port wrote. `check` emits both again
with the compiler under test, maps each list32 call sequence back to the sequence the
earlier entries took (`normalize`), and requires the result to equal the sealed assembly
byte for byte, with the FIR text unchanged. A change anywhere else in the emitted text,
an argument in another register, or an argument the earlier entry did not take, is red.

The seal names no toolchain pin, so moving a pin does not stale it; a later change to the
emitter or the lowering of these rows does, and retires the check with its record.

  abi3_delta.py capture --compiler OLD --compiler-head SHA --rows ROWS.json --out BASELINE.json
  abi3_delta.py check --compiler NEW [--baseline tests/backend/abi3-assembly-baseline.json]
  abi3_delta.py selftest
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
BASELINE = ROOT / 'tests/backend/abi3-assembly-baseline.json'
PREFIX = Path('.wolf-bin/reference')

# The list32 call sequences, each with the sequence the earlier entry took. `E` is the element size
# (spec/04-abi.md [abi.native.list.entries]); `X` is a frame address. Only these rewrites are allowed.
ELEM = r'movq \$(\d+), %{reg}'
ADDR = r'leaq (-?\d+\(%rbp\)), %{reg}'
FORMS = {
    'push': ([ELEM.format(reg='rsi'), ADDR.format(reg='rdx')], ['leaq {1}, %rsi']),
    'read': ([ELEM.format(reg='rdx'), ADDR.format(reg='rcx')], ['leaq {1}, %rdx']),
    'write': ([ELEM.format(reg='rdx'), ADDR.format(reg='rcx')], ['leaq {1}, %rdx']),
    'pop': ([ELEM.format(reg='rsi'), ADDR.format(reg='rdx')], ['leaq {1}, %rsi']),
    'slice': ([ELEM.format(reg='rcx')], []),
    'reserve': ([ELEM.format(reg='rdx')], []),
    'new': ([], []),
}
CALL = re.compile(r'^call __wolf_rt_list32_(new|push|read|write|pop|slice|reserve)$')


def normalize(text):
    """The text with every list32 call sequence written as the earlier entry's; (text, sites, unmatched)."""
    lines = text.split('\n')
    out, sites, unmatched = [], 0, 0
    for line in lines:
        match = CALL.match(line)
        if not match:
            out.append(line)
            continue
        sites += 1
        name = match.group(1)
        before, after = FORMS[name]
        tail = out[len(out) - len(before):] if before else []
        found = [re.fullmatch(pattern, have) for pattern, have in zip(before, tail)] if len(tail) == len(before) else [None]
        if before and not all(found):
            unmatched += 1
            out.append(line)
            continue
        groups = [g for m in found for g in m.groups()] if before else []
        del out[len(out) - len(before):]
        out.extend(form.format(*groups) for form in after)
        out.append('call __wolf_rt_list_' + name)
    return '\n'.join(out), sites, unmatched


def digest(data):
    return hashlib.sha256(data).hexdigest()


def emit(compiler, mode, source):
    env = dict(os.environ, SHELL='/bin/sh')
    p = subprocess.run([str(compiler), '--emit=' + mode, str(source)], cwd=ROOT, env=env,
                       capture_output=True, timeout=300)
    if p.returncode:
        raise RuntimeError(f'emission failed: {source} mode={mode} exit={p.returncode}')
    return p.stdout


def capture(compiler, compiler_head, rows_path, out):
    rows = sorted(json.loads(Path(rows_path).read_text()))
    assert len(rows) == len(set(rows)) and all(r.startswith('corpus/') and '..' not in Path(r).parts for r in rows)
    assert not out.exists(), 'never overwrite a sealed capture'
    sealed = []
    for name in rows:
        source = PREFIX / name
        asm = emit(compiler, 'asm', source)
        assert asm == emit(compiler, 'asm', source), 'nondeterministic baseline assembly: ' + name
        assert b'__wolf_rt_list32_' not in asm, 'the baseline compiler already emits list32 entries: ' + name
        sealed.append(dict(file=name, source_sha256=digest((ROOT / source).read_bytes()),
                           asm_sha256=digest(asm), fir_sha256=digest(emit(compiler, 'fir', source))))
        print('PASS abi3-capture ' + name, flush=True)
    out.write_text(json.dumps(dict(
        format=1, scope='the core rows before the wolf-abi-3 port; assembly and FIR text of the emitter before it',
        baseline_compiler_sha256=digest(Path(compiler).read_bytes()), baseline_compiler_head=compiler_head,
        source_argument_prefix=str(PREFIX) + '/', rows=sealed), indent=1, sort_keys=True) + '\n')
    print(f'PASS abi3-capture rows={len(sealed)}', flush=True)


def check(compiler, baseline):
    sealed = json.loads(Path(baseline).read_text())
    failed, sites_total = [], 0
    for row in sealed['rows']:
        source = PREFIX / row['file']
        problems = []
        if digest((ROOT / source).read_bytes()) != row['source_sha256']:
            problems.append('source changed')
        asm = emit(compiler, 'asm', source)
        if asm != emit(compiler, 'asm', source):
            problems.append('nondeterministic assembly')
        text, sites, unmatched = normalize(asm.decode())
        sites_total += sites
        if re.search(r'__wolf_rt_list_(new|push|read|write|pop|slice|reserve)\b', asm.decode()):
            problems.append('an entry wolf-abi-3 does not define')
        if unmatched:
            problems.append(f'{unmatched} list32 call(s) not in a known form')
        if digest(text.encode()) != row['asm_sha256']:
            problems.append('assembly differs beyond the list calls')
        if digest(emit(compiler, 'fir', source)) != row['fir_sha256']:
            problems.append('FIR text differs')
        if problems:
            failed.append(row['file'])
        print(('FAIL ' if problems else 'PASS ') + 'abi3-assembly ' + row['file'] + ' sites=' + str(sites)
              + ('' if not problems else ' ' + '; '.join(problems)), flush=True)
    print(('PASS' if not failed else 'FAIL') + f' abi3-assembly-delta rows={len(sealed["rows"])} '
          f'list32_sites={sites_total} failed={len(failed)}', flush=True)
    return int(bool(failed))


def selftest():
    old = ('movq -24(%rbp), %rdi\nleaq -32(%rbp), %rsi\ncall __wolf_rt_list_push\n'
           'movq -24(%rbp), %rdi\nmovq -40(%rbp), %rsi\nleaq -48(%rbp), %rdx\ncall __wolf_rt_list_read\n'
           'leaq -56(%rbp), %rdx\ncall __wolf_rt_list_write\nleaq -64(%rbp), %rsi\ncall __wolf_rt_list_pop\n'
           'movq -16(%rbp), %rdx\ncall __wolf_rt_list_slice\nmovq -8(%rbp), %rsi\ncall __wolf_rt_list_reserve\n'
           'movq $8, %rdi\ncall __wolf_rt_list_new\n')
    new = ('movq -24(%rbp), %rdi\nmovq $8, %rsi\nleaq -32(%rbp), %rdx\ncall __wolf_rt_list32_push\n'
           'movq -24(%rbp), %rdi\nmovq -40(%rbp), %rsi\nmovq $8, %rdx\nleaq -48(%rbp), %rcx\ncall __wolf_rt_list32_read\n'
           'movq $16, %rdx\nleaq -56(%rbp), %rcx\ncall __wolf_rt_list32_write\nmovq $1, %rsi\nleaq -64(%rbp), %rdx\n'
           'call __wolf_rt_list32_pop\nmovq -16(%rbp), %rdx\nmovq $8, %rcx\ncall __wolf_rt_list32_slice\n'
           'movq -8(%rbp), %rsi\nmovq $8, %rdx\ncall __wolf_rt_list32_reserve\nmovq $8, %rdi\ncall __wolf_rt_list32_new\n')
    text, sites, unmatched = normalize(new)
    assert (text, sites, unmatched) == (old, 7, 0), 'the seven forms do not map back'
    print('PASS abi3-normalize-seven-forms', flush=True)
    mutants = {
        'reserve-arguments-swapped': new.replace('movq -8(%rbp), %rsi\nmovq $8, %rdx\n', 'movq $8, %rsi\nmovq -8(%rbp), %rdx\n'),
        'read-destination-in-rdx': new.replace('movq $8, %rdx\nleaq -48(%rbp), %rcx\n', 'movq $8, %rcx\nleaq -48(%rbp), %rdx\n'),
        'push-without-size': new.replace('movq $8, %rsi\nleaq -32(%rbp), %rdx\n', 'leaq -32(%rbp), %rdx\n'),
        'another-line-changed': new.replace('movq -16(%rbp), %rdx\n', 'movq -24(%rbp), %rdx\n'),
    }
    for label, mutant in mutants.items():
        text, _, unmatched = normalize(mutant)
        assert text != old or unmatched, 'normalize accepted ' + label
        print('PASS abi3-normalize-rejects-' + label, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('capture', 'check', 'selftest'))
    parser.add_argument('--compiler', type=Path)
    parser.add_argument('--compiler-head')
    parser.add_argument('--rows', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--baseline', type=Path, default=BASELINE)
    a = parser.parse_args()
    selftest()
    if a.mode == 'selftest':
        return 0
    if a.compiler is None or not a.compiler.is_file():
        print('FAIL abi3-assembly: build the compiler first (not a skip)', flush=True)
        return 1
    if a.mode == 'capture':
        capture(a.compiler.resolve(), a.compiler_head, a.rows, a.out.resolve())
        return 0
    return check(a.compiler.resolve(), a.baseline)


if __name__ == '__main__':
    raise SystemExit(main())
