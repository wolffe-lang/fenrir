#!/usr/bin/env python3
"""Keep frozen predictions, F2 membership and every previous passing row honest."""
import argparse
import copy
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def resolve_placements(model, placements):
    """Linear in the frozen rows and the resolution table; no baseline moves."""
    pending = {r['file'] for r in model['rows'] if r['placement'] == 'placement-needs-ruling'}
    changes = {r['file']: r for r in placements['placements']}
    assert len(changes) == len(placements['placements']) and set(changes) == pending, 'incomplete or duplicate placement resolution'
    assert all(r['milestone'] in ('F3', 'F4', 'F7') and r.get('rule') for r in changes.values()), 'placement imported a later feature into F2'
    effective = {r['file']: changes[r['file']]['milestone'] if r['file'] in pending else r['placement'] for r in model['rows']}
    assert dict(Counter(effective.values())) == placements['effective_remainder_counts'], 'resolved placement counts disagree'
    return effective


def recorded_move(start, target, ledgers=None):
    """Follow the committed pin ledgers from the frozen baseline's identity to the live table's.

    Each ledger records one pin move (`old_reference` to `new_reference`); a step may lose no core
    row and no `same` row. Linear in the ledgers; an identity no ledger reaches is a red.
    """
    if ledgers is None:
        ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
    by_old = {}
    for ledger in ledgers:
        key = json.dumps(ledger['old_reference'], sort_keys=True)
        assert key not in by_old, 'two pin ledgers leave one identity'
        by_old[key] = ledger
    seen, here = set(), start
    while here != target:
        key = json.dumps(here, sort_keys=True)
        assert key not in seen and key in by_old, 'oracle identity changed without a recorded pin move'
        seen.add(key)
        step = by_old[key]
        assert not step['same_lost'] and not step['core_removed'], 'a recorded pin move lost a row'
        here = step['new_reference']
    return len(seen)


def pin_gains(start, target, ledgers=None):
    """The rows the recorded pin moves on the path from `start` to `target` added to the core as new sources.

    A row counts only when a ledger on that path lists it in `core_added` and places it, among its new rows,
    in milestone `core`; a ledger off the path (a stale or sideways identity) admits nothing.
    """
    if ledgers is None:
        ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
    by_old = {json.dumps(l['old_reference'], sort_keys=True): l for l in ledgers}
    gains, seen, here = set(), set(), start
    while here != target:
        key = json.dumps(here, sort_keys=True)
        if key in seen or key not in by_old:
            return set()
        seen.add(key)
        step = by_old[key]
        placed = {r['file'] for r in step.get('new_rows', []) if r.get('placement') == 'core'}
        gains |= set(step.get('core_added', [])) & placed
        here = step['new_reference']
    return gains


def frozen_placements(ledgers=None):
    """Every row some frozen model places: the original baseline, the fn08 membership rows and their placements, the
    F3 units' members, and every pin ledger's new rows and old core."""
    if ledgers is None:
        ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
    model = json.loads((ROOT / 'tests/types/fn08-membership.json').read_text())
    placements = json.loads((ROOT / 'tests/types/fn08-membership-placements.json').read_text())
    placed = {r['file'] for r in json.loads((ROOT / 'tests/numeric/baseline.json').read_text())['rows']}
    placed |= {r['file'] for r in model['rows']} | set(resolve_placements(model, placements))
    f3 = json.loads((ROOT / 'tests/types/f3-membership.json').read_text())
    placed |= {name for unit in f3['members'].values() for name in unit}
    for ledger in ledgers:
        placed |= {r['file'] for r in ledger.get('new_rows', [])} | set(ledger.get('old_core', []))
    return placed


def language_gains(ledgers=None, deltas=None):
    """The rows a language unit admits into the core.

    Each frozen `tests/types/fn*-language-delta.json` that names an `issue` must list every row a recorded pin ledger
    placed under that issue. Any other row it names must be one that no frozen model places (`frozen_placements`):
    a row fenrir refused for a construct no model had a place for. Its rows are its gains. The earlier tranche deltas
    name no issue: they are records, not admissions.
    """
    if ledgers is None:
        ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
    if deltas is None:
        deltas = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-language-delta.json'))]
    gains, anywhere = set(), None
    for delta in deltas:
        issue = delta.get('issue')
        if not issue:
            continue
        named = set(delta['rows'])
        assert len(named) == len(delta['rows']), f'the {issue} language delta names a row twice'
        placed = {r['file'] for ledger in ledgers for r in ledger.get('new_rows', []) if r.get('placement') == issue}
        if anywhere is None:
            anywhere = frozen_placements(ledgers)
        elsewhere = (named - placed) & anywhere
        assert placed <= named and not elsewhere, (
            f'the {issue} language delta does not match the frozen models: names {sorted(elsewhere)} a model places '
            f'elsewhere, misses {sorted(placed - named)} the ledgers place under {issue}')
        gains |= named
    return gains


def correction_gains(census, others, corrections=None, oracle=None):
    """The rows a frozen census correction admits into the core.

    Each `tests/types/*-correction.json` names rows fenrir's own misreading held out of the core. It admits them only
    while each file it says was misread is an entry in tests/oracle.json, and only if it names every core row of its
    directory that nothing else (`others`) admits: no more, no fewer. A named row that does not enter the core must be
    held by name or by construct: a named refusal (tests/types/core-refusals.json, with its issue), or out of the core
    under a construct the census names. It is then not admitted.
    """
    if corrections is None:
        corrections = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('*-correction.json'))]
    if not corrections:
        return set()
    if oracle is None:
        oracle = json.loads((ROOT / 'tests/oracle.json').read_text())
    entries = {r['file'] for r in oracle['rows'] if not r.get('member')}
    core = {r['file'] for r in census['rows'] if r['cls'] == 'core'}
    held = {r['file'] for r in census['rows']
            if r['cls'] == 'named-refusal' or (r['cls'] == 'out-of-core' and r.get('construct'))}
    gains = set()
    for record in corrections:
        what = record['correction']
        named = set(record['rows'])
        assert len(named) == len(record['rows']), f'the {what} correction names a row twice'
        assert set(record['misread']) <= entries, (f'the {what} correction holds while its misread files are entries, '
                                                   f'but the oracle records {sorted(set(record["misread"]) - entries)} as members')
        assert named <= core | held, (f'the {what} correction names rows neither in the core nor held by name or '
                                      f'construct: {sorted(named - core - held)}')
        here = {f for f in core if f.rsplit('/', 1)[0] == record['directory']} - others
        assert here == named & core, (f'the {what} correction does not match its directory\'s core: names '
                                      f'{sorted((named & core) - here)} admitted otherwise, misses {sorted(here - named)}')
        gains |= named & core
    return gains


def validate(census, verdicts=None, ledgers=None, deltas=None, corrections=None):
    model = json.loads((ROOT / 'tests/types/fn08-membership.json').read_text())
    baseline_path = ROOT / 'tests/numeric/baseline.json'
    assert hashlib.sha256(baseline_path.read_bytes()).hexdigest() == model['inputs_sha256']['tests/lower/core-verdicts.json'], 'frozen baseline digest changed'
    baseline = json.loads(baseline_path.read_text())
    original = {r['file'] for r in baseline['rows'] if r['verdict'] == 'same'}
    assert len(original) == 180 and len(baseline['rows']) == 180, 'incomplete original baseline'
    frozen = {r['file']: r for r in model['rows']}
    assert len(frozen) == len(model['rows']) == 223, 'incomplete former ceiling remainder'
    assert sum(model['placement_counts'].values()) == 223, 'membership counts changed'
    assert {bucket: sum(r['placement'] == bucket for r in frozen.values()) for bucket in model['placement_counts']} == model['placement_counts'], 'membership partition does not match rows'
    placements = json.loads((ROOT / 'tests/types/fn08-membership-placements.json').read_text())
    effective = resolve_placements(model, placements)
    inside = {name for name, milestone in effective.items() if milestone == 'F2'}
    assert len(original | inside) == model['corrected_F2']['confirmed_members'] == 290, 'confirmed membership changed'
    tranche, = [t for t in model['ordered_F2_tranches'] if t['id'] == 'integer']
    predicted = set(tranche['rows'])
    assert len(predicted) == len(tranche['rows']) == tranche['additional_same_predicted'] == 60, 'integer prediction changed'
    current = {r['file']: r for r in census['rows']}
    assert len(current) == len(census['rows']), 'duplicate census row'
    selected = {name for name, row in current.items() if row['cls'] == 'core'}
    assert original <= selected, 'lost original core row: ' + str(sorted(original - selected))
    assert predicted <= selected, 'missing frozen integer row: ' + str(sorted(predicted - selected))
    # A later milestone's rows enter the core only through their own frozen membership: the members of
    # every F3 unit up to the one met (tests/types/f3-membership.json `met_through`), none placed in F2.
    f3 = json.loads((ROOT / 'tests/types/f3-membership.json').read_text())
    units = ('F3b', 'F3c', 'F3d', 'F3e-1', 'F3e-2')
    met = units[:units.index(f3['met_through']) + 1] if f3.get('met_through') else ()
    later = {name for unit in met for name in f3['members'][unit]}
    assert not later & (original | inside), 'an F3 member is also placed in F2'
    # A pin move's new sources enter the core only through its recorded ledger (core_added, placed `core`).
    live = verdicts if verdicts is not None else json.loads((ROOT / 'tests/lower/core-verdicts.json').read_text())
    gained = pin_gains(baseline['identity'], live['identity'], ledgers) | language_gains(ledgers, deltas)
    gained |= correction_gains(census, original | inside | later | gained, corrections)
    assert selected <= original | inside | later | gained, 'unruled or later-milestone row entered F2: ' + str(sorted(selected - original - inside - later - gained))
    for name in selected - original - later - gained:
        assert current[name]['sha256'] == frozen[name]['sha256'], 'changed frozen corpus source: ' + name
    if verdicts is not None:
        observed = {r['file']: r for r in verdicts['rows']}
        assert len(observed) == len(verdicts['rows']) and set(observed) == selected, 'incomplete execution selection'
        recorded_move(baseline['identity'], verdicts['identity'], ledgers)
        bad = [name for name, row in observed.items() if row['verdict'] != 'same']
        assert not bad, 'non-parity execution rows: ' + str(sorted(bad))
        assert verdicts['counts']['same'] == len(selected), 'execution count disagrees'
    return selected, original, predicted


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--census', type=Path, default=ROOT / 'tests/types/census.json')
    p.add_argument('--verdicts', type=Path)
    p.add_argument('--self-test', action='store_true')
    args = p.parse_args()
    census = json.loads(args.census.read_text())
    verdicts = json.loads(args.verdicts.read_text()) if args.verdicts else None
    try:
        selected, original, predicted = validate(census, verdicts)
        if args.self_test:
            model = json.loads((ROOT / 'tests/types/fn08-membership.json').read_text())
            placements = json.loads((ROOT / 'tests/types/fn08-membership-placements.json').read_text())
            for label in ('missing-resolution', 'F2-smuggling'):
                broken = copy.deepcopy(placements)
                if label == 'missing-resolution': broken['placements'].pop()
                else: broken['placements'][0]['milestone'] = 'F2'
                try: resolve_placements(model, broken)
                except AssertionError: print('PASS numeric-membership-rejects-' + label)
                else: raise AssertionError('membership accepted ' + label)
            for label, name in [('original', sorted(original)[0]), ('predicted', sorted(predicted)[0])]:
                broken = copy.deepcopy(census)
                next(r for r in broken['rows'] if r['file'] == name)['cls'] = 'out-of-core'
                try:
                    validate(broken)
                except AssertionError:
                    print('PASS numeric-membership-rejects-lost-' + label)
                else:
                    raise AssertionError('membership accepted a lost ' + label + ' row')
            # A member of an F3 unit not yet met may not enter the core either.
            f3 = json.loads((ROOT / 'tests/types/f3-membership.json').read_text())
            units = ('F3b', 'F3c', 'F3d', 'F3e-1', 'F3e-2')
            first_unmet = units[units.index(f3['met_through']) + 1]
            unmet = next(name for name in f3['members'][first_unmet] if name not in selected)
            broken = copy.deepcopy(census)
            next(r for r in broken['rows'] if r['file'] == unmet)['cls'] = 'core'
            try:
                validate(broken)
            except AssertionError:
                print('PASS numeric-membership-rejects-unmet-F3-member')
            else:
                raise AssertionError('membership accepted a member of an unmet F3 unit')
            broken = copy.deepcopy(census)
            pending = next(r['file'] for r in json.loads((ROOT / 'tests/types/fn08-membership.json').read_text())['rows'] if r['placement'] == 'placement-needs-ruling')
            next(r for r in broken['rows'] if r['file'] == pending)['cls'] = 'core'
            try:
                validate(broken)
            except AssertionError:
                print('PASS numeric-membership-rejects-later-row')
            else:
                raise AssertionError('membership accepted a later-milestone row')
            if verdicts is not None and verdicts['identity'] != json.loads((ROOT / 'tests/numeric/baseline.json').read_text())['identity']:
                ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
                for label in ('unrecorded-pin-move', 'pin-move-losing-a-row'):
                    broken = copy.deepcopy(ledgers)
                    last = next(l for l in broken if l['new_reference'] == verdicts['identity'])
                    if label == 'unrecorded-pin-move':
                        digest = last['new_reference']['oracle_pins_sha256']
                        last['new_reference'] = dict(last['new_reference'], oracle_pins_sha256=('0' if digest[0] != '0' else '1') + digest[1:])
                    else:
                        last['same_lost'] = [sorted(original)[0]]
                    try:
                        recorded_move(json.loads((ROOT / 'tests/numeric/baseline.json').read_text())['identity'], verdicts['identity'], broken)
                    except AssertionError:
                        print('PASS numeric-membership-rejects-' + label)
                    else:
                        raise AssertionError('membership accepted an ' + label)
            if verdicts is not None:
                start = json.loads((ROOT / 'tests/numeric/baseline.json').read_text())['identity']
                ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
                gains = pin_gains(start, verdicts['identity'], ledgers)
                if gains:
                    gain = sorted(gains)[0]
                    last = next(i for i, l in enumerate(ledgers) if gain in l.get('core_added', []))
                    for label in ('unledgered-gain', 'gain-placed-elsewhere', 'ledger-off-the-path'):
                        broken = copy.deepcopy(ledgers)
                        step = broken[last]
                        if label == 'unledgered-gain':
                            step['core_added'] = [f for f in step['core_added'] if f != gain]
                        elif label == 'gain-placed-elsewhere':
                            next(r for r in step['new_rows'] if r['file'] == gain)['placement'] = 'F7'
                        else:
                            digest = step['old_reference']['oracle_pins_sha256']
                            step['old_reference'] = dict(step['old_reference'], oracle_pins_sha256=('0' if digest[0] != '0' else '1') + digest[1:])
                        try:
                            validate(census, None, broken)
                        except AssertionError:
                            print('PASS numeric-membership-rejects-' + label)
                        else:
                            raise AssertionError('membership accepted ' + label)
            deltas = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-language-delta.json'))]
            issued = [i for i, d in enumerate(deltas) if d.get('issue')]
            if issued:
                ledgers = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-pin-delta.json'))]
                placed_elsewhere = sorted(frozen_placements(ledgers) - set().union(*(set(d.get('rows', [])) for d in deltas)))[0]
                placed = {(r.get('placement'), r['file']) for ledger in ledgers for r in ledger.get('new_rows', [])}
                rows = [(i, f, (deltas[i]['issue'], f) in placed) for i in issued for f in deltas[i]['rows']]
                for label in ('language-delta-row-placed-elsewhere', 'language-delta-missing-row',
                              'language-delta-missing-unplaced-row'):
                    broken = copy.deepcopy(deltas)
                    if label == 'language-delta-row-placed-elsewhere':
                        broken[issued[0]]['rows'] = sorted(broken[issued[0]]['rows'] + [placed_elsewhere])
                    else:
                        # A row a ledger places under the issue is missed by the delta itself; one no model places
                        # leaves a core row nothing admits.
                        at, gone = next((i, f) for i, f, by_ledger in rows if by_ledger == (label == 'language-delta-missing-row'))
                        broken[at]['rows'].remove(gone)
                    try:
                        if label == 'language-delta-missing-unplaced-row':
                            validate(census, None, None, broken)
                        else:
                            language_gains(ledgers, broken)
                    except AssertionError:
                        print('PASS numeric-membership-rejects-' + label)
                    else:
                        raise AssertionError('membership accepted a ' + label)
            corrections = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('*-correction.json'))]
            if corrections:
                for label in ('correction-missing-row', 'correction-misread-still-member', 'correction-row-unheld'):
                    broken = copy.deepcopy(corrections)
                    target = broken[0]
                    oracle = json.loads((ROOT / 'tests/oracle.json').read_text())
                    trial = census
                    if label == 'correction-missing-row':
                        target['rows'] = target['rows'][1:]
                    elif label == 'correction-misread-still-member':
                        next(r for r in oracle['rows'] if r['file'] == target['misread'][0])['member'] = True
                    else:
                        trial = copy.deepcopy(census)
                        lost = next(r for r in trial['rows'] if r['file'] in set(target['rows']) and r['cls'] == 'core')
                        lost.update(cls='out-of-core', construct=None)
                    try:
                        correction_gains(trial, set(), broken, oracle)
                    except AssertionError:
                        print('PASS numeric-membership-rejects-' + label)
                    else:
                        raise AssertionError('membership accepted a ' + label)
        print('PASS numeric-membership original=180 predicted=60 current=' + str(len(selected)) + ' beyond-prediction=' + str(len(selected - original - predicted)))
        return 0
    except AssertionError as exc:
        print('FAIL numeric-membership ' + str(exc), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
