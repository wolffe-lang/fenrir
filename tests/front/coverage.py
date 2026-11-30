#!/usr/bin/env python3
"""Check production/anchor row ownership against both pinned key sets.

A target listed under `pending` by name owes no rows while every pinned reference refuses its witnesses."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]

def pending_targets(coverage, productions, anchors):
    """Grammar the pinned spec states but no released compiler accepts, listed by name: it owes no rows yet.

    Each entry names its target, whether it is a production or an anchor, why it is pending, and the spec's own
    pending programs that witness it (`pending_expired` turns the exemption off once a pinned reference accepts one).
    """
    pending = coverage.get("pending", [])
    names = [entry["target"] for entry in pending]
    assert len(names) == len(set(names)), "pending target listed twice"
    for entry in pending:
        keys = productions if entry["kind"] == "production" else anchors if entry["kind"] == "anchor" else None
        assert keys is not None and entry["target"] in keys, "pending target is not in the pinned grammar: " + entry["target"]
        assert entry["reason"].strip() and entry["witnesses"], "pending target without a reason or a witness: " + entry["target"]
    return set(names)


def check(rows, coverage, productions, anchors):
    assert set(coverage["productions"]) == productions, "production key set changed"
    assert set(coverage["anchors"]) == anchors, "anchor key set changed"
    assert set(coverage["scoped"]) == {k for k in anchors if k.startswith(("gram.fmt", "gram.version"))}, "scope changed"
    targets = productions | anchors
    owed = targets - pending_targets(coverage, productions, anchors)
    observed = {}
    for row in rows:
        target = row["target"]
        assert target in targets and row["family"] in coverage["families"], "unknown row owner"
        assert row["exit"] in (0, 2) and row["source"], "unexecutable row"
        if row["exit"] == 2:
            assert re.fullmatch(r"E\d{4}", row["code"]), "negative row without code"
        observed.setdefault(target, set()).add(row["exit"])
    assert owed <= set(observed), "missing row owner"
    assert all(verdicts == {0, 2} for verdicts in observed.values()), "missing positive or negative row"


def parse_verdicts(spec, coverage, tools):
    """Each pinned reference tool's parse-phase verdict on every pending witness: {(tool, witness): verdict}."""
    import subprocess
    verdicts = {}
    for entry in coverage.get("pending", []):
        for witness in entry["witnesses"]:
            for name, tool in tools.items():
                if (name, witness) in verdicts:
                    continue
                if not Path(tool).is_file():
                    raise OSError("pinned reference " + name + " is not staged (tools/fetch-toolchain); not a skip")
                p = subprocess.run([str(tool), "conform-run", str(spec / witness), "--json", "--phase=parse"],
                                   capture_output=True, timeout=120)
                verdicts[(name, witness)] = json.loads(p.stdout).get("verdict")
    return verdicts


def pending_expired(coverage, verdicts):
    """A pending target whose witness a pinned reference parses is pending no longer: it owes rows."""
    expired = []
    for entry in coverage.get("pending", []):
        for witness in entry["witnesses"]:
            for (name, seen), verdict in sorted(verdicts.items()):
                if seen == witness and verdict == "pass":
                    expired.append(f"{entry['target']}: {name} accepts {witness}")
    return expired


def main():
    p = argparse.ArgumentParser()
    p.add_argument("spec", type=Path)
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    try:
        rows = json.loads((ROOT / "tests/front/grammar.json").read_text())
        coverage = json.loads((ROOT / "tests/front/coverage.json").read_text())
        productions = set(re.findall(r"^(\w+)\s*::=", (a.spec / "grammar.ebnf").read_text(), re.M))
        anchors = {k for k in json.loads((a.spec / "anchors.json").read_text())["anchors"] if k.startswith("gram.")}
        check(rows, coverage, productions, anchors)
        tools = {"wolf": ROOT / ".wolf-bin/wolf", "lupin": ROOT / ".wolf-bin/lupin"}
        verdicts = parse_verdicts(a.spec, coverage, tools)
        expired = pending_expired(coverage, verdicts)
        assert not expired, "pending grammar is accepted by a pinned reference and owes rows: " + "; ".join(expired)
        for (name, witness), verdict in sorted(verdicts.items()):
            print(f"PASS coverage-pending-still-refused {name} {witness} {verdict}")
        if a.self_test:
            pending = pending_targets(coverage, productions, anchors)
            accepted = dict(verdicts)
            accepted[sorted(verdicts)[0]] = "pass"
            if pending_expired(coverage, accepted):
                print("PASS coverage-pending-expires-when-a-reference-accepts")
            else:
                raise AssertionError("a pending exemption survived a reference that accepts its witness")
            for entry in coverage.get("pending", []):
                gone = dict(coverage, pending=[e for e in coverage["pending"] if e is not entry] +
                            [dict(entry, target=entry["target"] + "_unknown")])
                try:
                    check(rows, gone, productions, anchors)
                except AssertionError:
                    print("PASS coverage-pending-rejects-unknown-target " + entry["target"])
                else:
                    raise AssertionError("a pending entry outside the pinned grammar was accepted")
            for target in sorted((productions | anchors) - pending):
                broken = [r for r in rows if not (r["target"] == target and r["exit"] == 0)]
                try:
                    check(broken, coverage, productions, anchors)
                except AssertionError:
                    print("PASS coverage-rejects-missing-positive " + target)
                else:
                    raise AssertionError("coverage cannot reject missing row: " + target)
            changed = dict(coverage, anchors=coverage["anchors"][:-1])
            try:
                check(rows, changed, productions, anchors)
            except AssertionError:
                print("PASS registry-rejects-dropped-anchor")
            else:
                raise AssertionError("registry gate cannot reject a dropped anchor")
        print(f"coverage: {len(productions)} productions, {len(anchors)} anchors; {len(coverage['scoped'])} scoped acceptance/integrity only; "
              f"{len(coverage.get('pending', []))} pending by name ({', '.join(e['target'] for e in coverage.get('pending', []))}); {len(rows)} executable rows")
        return 0
    except (AssertionError, OSError, KeyError, ValueError) as exc:
        print("FAIL grammar-coverage: " + str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
