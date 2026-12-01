#!/usr/bin/env python3
"""Derive a pin-only ledger (fn07-pin-delta.json's shape) from the tables before and after a pin move.

  pin_delta.py --old-oracle OLD --old-census OLD --old-verdicts OLD --head SHA --reasons REASONS.json \
               --placements PLACEMENTS.json --output tests/types/fn09-pin-delta.json

The new tables are the committed ones (tests/oracle.json, tests/types/census.json,
tests/lower/core-verdicts.json). Every changed native observation needs a reason, either the
unstable-row reason (both captures disagree on it already) or an entry in REASONS; a missing reason
stops the derivation rather than writing a ledger that hides a change. Linear in the rows.

  pin_delta.py --check LEDGER

re-derives the ledger's core and `same` movement from the committed census and verdict table and the old
sets the ledger keeps (`old_core`, `old_same`, written by the derivation since the wolf 0.2.42 move), and
fails, naming the field, when a recorded field differs or when the move lost a core row or a `same` row. Rows a
later language unit admitted (a frozen tests/types/fn*-language-delta.json naming this ledger) joined the core after
the move, so the movement leaves them out; each must be one this ledger placed under that unit's issue, or one it did
not place at all (a row no frozen model places, which the unit admits). So do the rows
a census correction (tests/types/*-correction.json naming this ledger) admits; each must be one this ledger neither
placed nor kept in the core.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ('stdout', 'stdout_sha256', 'trap_kind', 'trap_message', 'trap_site', 'verdict')
UNSTABLE = 'Both capture sets identify this race/UB row as unstable; this observed change is not attributed to the pin.'


def native(row):
    obs = row.get('native_run') or row.get('wolf') or {}
    return {k: obs.get(k) for k in FIELDS} if obs else None


def later_units(path, deltas=None):
    """Each language delta that admits rows over the ledger at `path`, by its issue: {issue: rows}. The deltas of one
    issue (a unit landed in stages) are joined."""
    if deltas is None:
        deltas = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('fn*-language-delta.json'))]
    units = {}
    for d in deltas:
        if d.get('issue') and d.get('ledger') == path:
            units.setdefault(d['issue'], set()).update(d['rows'])
    return units


def later_corrections(path, corrections=None):
    """Each census correction over the ledger at `path`, by what it corrects: {correction: rows}."""
    if corrections is None:
        corrections = [json.loads(p.read_text()) for p in sorted((ROOT / 'tests/types').glob('*-correction.json'))]
    return {c['correction']: set(c['rows']) for c in corrections if c.get('ledger') == path}


def movement(ledger, census, verdicts, later=frozenset()):
    """The core and `same` movement from the ledger's old sets to the committed tables, less the `later` rows."""
    old_core, old_same = set(ledger['old_core']), set(ledger['old_same'])
    new_core = {r['file'] for r in census['rows'] if r['cls'] == 'core'} - set(later)
    new_same = {r['file'] for r in verdicts['rows'] if r['verdict'] == 'same'} - set(later)
    return dict(core_added=sorted(new_core - old_core), core_removed=sorted(old_core - new_core),
                same_added=sorted(new_same - old_same), same_lost=sorted(old_same - new_same))


def check(ledger, census, verdicts, units=None, corrections=None):
    """Every failed condition, as a line naming its field; an empty list is a pass."""
    problems = []
    if verdicts['identity'] != ledger['new_reference']:
        problems.append('new_reference: the ledger does not end at the committed verdict table\'s identity')
    later = set()
    placed_any = {r['file'] for r in ledger.get('new_rows', [])} | set(ledger['old_core'])
    for issue, rows in sorted((units or {}).items()):
        placed = {r['file'] for r in ledger.get('new_rows', []) if r.get('placement') == issue}
        elsewhere = (rows - placed) & placed_any
        if elsewhere or not placed <= rows:
            problems.append(f'{issue}: its language delta names {sorted(elsewhere)[:5]} this ledger places elsewhere '
                            f'and misses {sorted(placed - rows)[:5]}')
        later |= rows - elsewhere
    for what, rows in sorted((corrections or {}).items()):
        if rows & placed_any:
            problems.append(f'{what}: its correction names {sorted(rows & placed_any)[:5]}, which this ledger placed or '
                            f'kept in the core')
        later |= rows - placed_any
    moved = movement(ledger, census, verdicts, later)
    for field, rows in moved.items():
        if rows != ledger[field]:
            problems.append(f'{field}: recorded {len(ledger[field])}, the committed tables give {len(rows)}: '
                            f'{sorted(set(rows) ^ set(ledger[field]))[:5]}')
    for field in ('core_removed', 'same_lost'):
        if moved[field]:
            problems.append(f'{field}: the move lost {moved[field][:5]}')
    return problems


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--check':
        load = lambda p: json.loads(Path(p).read_text())
        ledger = load(sys.argv[2])
        path = Path(sys.argv[2]).resolve().relative_to(ROOT).as_posix()
        units, corrections = later_units(path), later_corrections(path)
        problems = check(ledger, load(ROOT / 'tests/types/census.json'), load(ROOT / 'tests/lower/core-verdicts.json'),
                         units, corrections)
        for problem in problems:
            print('FAIL pin-ledger ' + problem, flush=True)
        if not problems:
            print('PASS pin-ledger ' + json.dumps({k: len(ledger[k]) for k in
                                                   ('core_added', 'core_removed', 'same_added', 'same_lost')},
                                                  sort_keys=True)
                  + ''.join(f'; {len(rows)} admitted later by {issue}' for issue, rows in sorted(units.items()))
                  + ''.join(f'; {len(rows)} by the correction of {what}' for what, rows in sorted(corrections.items())),
                  flush=True)
        return int(bool(problems))
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('old-oracle', 'old-census', 'old-verdicts', 'reasons', 'placements', 'output'):
        ap.add_argument('--' + name, type=Path, required=True)
    ap.add_argument('--head', required=True)
    a = ap.parse_args()
    load = lambda p: json.loads(Path(p).read_text())
    old_o, new_o = load(a.old_oracle), load(ROOT / 'tests/oracle.json')
    old_c, new_c = load(a.old_census), load(ROOT / 'tests/types/census.json')
    old_v, new_v = load(a.old_verdicts), load(ROOT / 'tests/lower/core-verdicts.json')
    reasons, placements = load(a.reasons), load(a.placements)
    oi, ni = {r['file']: r for r in old_o['rows']}, {r['file']: r for r in new_o['rows']}
    unstable = set(old_o.get('repeat_changes', [])) | set(new_o.get('repeat_changes', []))
    changes, relation_changes, missing = [], [], []
    for name in sorted(set(oi) & set(ni)):
        o, n = oi[name], ni[name]
        if o['relation'] != n['relation']:
            relation_changes.append(dict(file=name, old=o['relation'], new=n['relation']))
        if native(o) != native(n):
            reason = UNSTABLE if name in unstable else reasons.get(name)
            if reason is None:
                missing.append(name)
            changes.append(dict(file=name, old=native(o), new=native(n), reason=reason,
                                source_changed=o['sha256'] != n['sha256'], unstable=name in unstable))
    if missing:
        raise SystemExit('pin-delta: changed native observation without a reason: ' + ', '.join(missing))
    oc, nc = {r['file']: r for r in old_c['rows']}, {r['file']: r for r in new_c['rows']}
    added = sorted(set(nc) - set(oc))
    assert set(placements) == set(added), 'every added source needs a placement, and only those'
    old_core = {f for f, r in oc.items() if r['cls'] == 'core'}
    new_core = {f for f, r in nc.items() if r['cls'] == 'core'}
    old_same = {r['file'] for r in old_v['rows'] if r['verdict'] == 'same'}
    new_same = {r['file'] for r in new_v['rows'] if r['verdict'] == 'same'}
    data = dict(
        format=1, scope='pin-only observations; no language implementation change', head=a.head,
        old_reference=old_v['identity'], new_reference=new_v['identity'],
        old_rows=len(oi), new_rows_total=len(ni),
        new_rows=[dict(file=f, cls=nc[f]['cls'], expected=ni[f].get('expected'), native=native(ni[f]),
                       relation=ni[f]['relation'], placement=placements[f]['milestone'], rule=placements[f]['rule'])
                  for f in added],
        removed_rows=sorted(set(oc) - set(nc)),
        relation_changes=relation_changes, native_changes=changes,
        census_class_changes=[dict(file=f, old=oc[f]['cls'], new=nc[f]['cls'])
                              for f in sorted(set(oc) & set(nc)) if oc[f]['cls'] != nc[f]['cls']],
        census_counts=dict(old=old_c['counts'], new=new_c['counts']),
        core_added=sorted(new_core - old_core), core_removed=sorted(old_core - new_core),
        same_added=sorted(new_same - old_same), same_lost=sorted(old_same - new_same),
        old_core=sorted(old_core), old_same=sorted(old_same),
        candidate_counts=new_v['counts'])
    a.output.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
    print('pin-delta: ' + json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in data.items()
                                      if k in ('new_rows', 'removed_rows', 'relation_changes', 'native_changes',
                                               'census_class_changes', 'core_added', 'core_removed',
                                               'same_added', 'same_lost')}, sort_keys=True))


if __name__ == '__main__':
    raise SystemExit(main())
