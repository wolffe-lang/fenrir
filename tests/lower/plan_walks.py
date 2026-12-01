#!/usr/bin/env python3
"""A unit plans its outer writes once (src/lower/outer.lu, src/lower/driver.lu).

The outer-write plan is a least fixpoint: its walk over the program repeats until no function is newly proven fresh.
The driver makes the plan for its named refusals and hands it to lowering; lowering must not make it again, since
each plan costs the fixpoint's whole walk. With FENRIR_PLAN_WALKS=1 fenrir writes one `PLAN-WALKS rounds=R` line
to stderr per plan it computes. This row compiles a program whose fresh-callee chain takes several rounds and requires
exactly one such line, and the same FIR as without the variable.

  plan_walks.py --compiler FENRIR --out DIR
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

SOURCE = '''fn base() -> List[str] {
    List[str]()
}

fn middle() -> List[str] {
    base()
}

fn top() -> List[str] {
    middle()
}

fn main() {
    var out = List[str]()
    region s {
        var xs = top()
        region t {
            (mut xs).push(copy "z{3}")
        }
        out = copy xs
    }
    print("{out.len} {out[0]}")
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    work = a.out.resolve() / 'plan-walks'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(SOURCE)
    compiler = str(a.compiler.resolve())
    quiet = subprocess.run([compiler, '--emit=fir', 'main.lu'], cwd=work, capture_output=True,
                           env={k: v for k, v in os.environ.items() if k != 'FENRIR_PLAN_WALKS'})
    counted = subprocess.run([compiler, '--emit=fir', 'main.lu'], cwd=work, capture_output=True,
                             env=dict(os.environ, FENRIR_PLAN_WALKS='1'))
    lines = re.findall(r'^PLAN-WALKS rounds=(\d+)$', counted.stderr.decode(errors='replace'), re.M)
    failures = 0
    ok = quiet.returncode == 0 and b'PLAN-WALKS' not in quiet.stderr
    print(('PASS' if ok else 'FAIL') + ' plan-walks-quiet no PLAN-WALKS line without FENRIR_PLAN_WALKS'
          + ('' if ok else f': exit {quiet.returncode} {quiet.stderr[:200]!r}'), flush=True)
    failures += not ok
    ok = counted.returncode == 0 and counted.stdout == quiet.stdout
    print(('PASS' if ok else 'FAIL') + ' plan-walks-same-fir the FIR is the same with and without FENRIR_PLAN_WALKS'
          + ('' if ok else f': exit {counted.returncode}'), flush=True)
    failures += not ok
    ok = len(lines) == 1
    walks = sum(int(r) for r in lines)
    print(('PASS' if ok else 'FAIL') + f' plan-walks-once {len(lines)} plan(s) computed, {walks} walk(s); one plan takes '
          f'{lines[0] if lines else "?"} round(s)', flush=True)
    failures += not ok
    print(f'plan-walks: {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
