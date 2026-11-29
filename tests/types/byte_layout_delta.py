#!/usr/bin/env python3
"""Check the separate measured byte-layout closure without rewriting F3c history.

The sealed baseline is F3c's original 423-row result. This closure restores only
its previously excluded byte-ledger member. Both engine records are identified
separately; this is neither new source admission nor a milestone-completion claim.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
module_spec = importlib.util.spec_from_file_location('byte_layout_base', HERE / 'fn09_delta.py')
base = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(base)
membership_spec = importlib.util.spec_from_file_location('byte_layout_membership', base.ROOT / 'tools/f3membership.py')
membership = importlib.util.module_from_spec(membership_spec)
membership_spec.loader.exec_module(membership)
FILES = {
    'before_census': 'tests/types/f3c-measured-census.json',
    'before_verdicts': 'tests/types/f3c-measured-native.json',
    'after_census': 'tests/types/byte-layout-measured-census.json',
    'native': 'tests/types/byte-layout-measured-native.json',
    'interpreter': 'tests/types/byte-layout-measured-interpreter.json',
    'membership': 'tests/types/byte-layout-membership.json',
    'oracle': 'tests/oracle.json',
    'measurement': 'tests/types/byte-layout-measurement.json',
}
UNITS = ('F3b', 'F3c', 'F3d', 'F3e-1', 'F3e-2')
SPEC = dict(label='byte-layout-delta', files=FILES,
            table=base.ROOT / 'tests/types/byte-layout-language-delta.json',
            base='3aa3f0929fc785d3bd36c01f8a8ea3f16bca21a6',
            tranches=('F3c',), baseline=423, frozen=47, predicted=1,
            groups=lambda model: [dict(id=unit, rows=model['members'][unit]) for unit in UNITS],
            scope='Byte-layout prerequisite closure of one named storage difference; no new source syntax or milestone completion.')
original_derive = base.derive


def derive(inputs, head, record_digest, spec=SPEC):
    errors = membership.cumulative_problems(inputs['membership'])
    assert not errors, '; '.join(errors)
    proof = inputs['measurement']
    assert proof['measurement_head'] == head, 'measurement head differs'
    records = proof['records_sha256']
    assert set(records) == {'native', 'interpreter'}
    assert all(re.fullmatch('[0-9a-f]{64}', value) for value in records.values())
    assert records['native'] == record_digest and records['native'] != records['interpreter']
    for name in ('native', 'interpreter', 'after_census'):
        actual = hashlib.sha256((base.ROOT / FILES[name]).read_bytes()).hexdigest()
        assert actual == proof['tables_sha256'][name], 'sealed measurement bytes differ: ' + name
    result = original_derive(inputs, head, record_digest, spec)
    assert [row['file'] for row in result['execution_changes']] == ['corpus/memory/byte_list_ledger.lu']
    result['measurement_records_sha256'] = records
    return result


base.derive = derive
if __name__ == '__main__':
    if '--self-test' in sys.argv:
        model = json.loads((base.ROOT / FILES['membership']).read_text())
        assert not membership.cumulative_problems(model)
        for unit in UNITS:
            broken = copy.deepcopy(model)
            broken['cumulative'][unit] -= 1
            assert membership.cumulative_problems(broken), 'stale cumulative forecast accepted'
            print('PASS byte-layout-rejects-stale-cumulative-' + unit, flush=True)
        broken = copy.deepcopy(model)
        del broken['cumulative']['F3c']
        assert membership.cumulative_problems(broken), 'missing cumulative forecast accepted'
        print('PASS byte-layout-rejects-missing-cumulative-unit', flush=True)
    raise SystemExit(base.main(SPEC, __doc__))
