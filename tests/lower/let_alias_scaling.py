#!/usr/bin/env python3
"""Bound alias-analysis growth by child CPU, with an explicit quadratic red control."""
import argparse
import math
from pathlib import Path
import resource
import subprocess

SIZES = (32, 320, 3200)
ROUNDS = 3
CPU_FLOOR = 0.001
RATIO_LIMIT = 20


def linear(values):
    if len(values) != len(SIZES) or any(not math.isfinite(v) or v < 0 for v in values):
        return False
    points = [max(CPU_FLOOR, v) for v in values]
    return all(b <= RATIO_LIMIT * a for a, b in zip(points, points[1:]))


def selftest():
    assert linear([0.02, 0.2, 2.0])
    assert linear([0.001, 0.003, 0.02])
    assert not linear([0.02, 2.0, 200.0]), 'the quadratic control must be red'
    assert not linear([0.02, 0.2, float('nan')])
    assert not linear([0.02, -1, 1])
    assert not linear([0.02, 0.2])
    print('PASS let-alias-analysis-scaling-selftest linear accepted; quadratic and invalid points rejected', flush=True)


def source(n, family):
    if family == 'chain':
        lines = ['fn length(xs: List[int]) -> int {', '    let a0 = xs']
        lines += [f'    let a{i} = a{i - 1}' for i in range(1, n)]
        lines += [f'    a{n - 1}.len', '}']
    elif family == 'siblings':
        lines = ['fn length(xs: List[List[int]]) -> int {']
        lines += [f'    let a{i} = xs[{i}]' for i in range(n)]
        lines += ['    var total = 0']
        lines += [f'    total += a{i}.len' for i in range(n)]
        lines += ['    total', '}']
    else:
        # Keep the path below the parser's nesting rail. The alias makes the read scan reach this unrelated
        # call-rooted paths: rescanning every prefix is quadratic even though the alias chain is short. Three
        # independent paths make that real quadratic exceed the ratio allowance without increasing nesting.
        path = 'make()' + '.children[0]' * (n // 4) + '.children.len'
        lines = ['struct Node { children: List[Node] }',
                 'fn make() -> Node { Node { children: List[Node]() } }',
                 'fn length(xs: List[int]) -> int {', '    let a = xs',
                 f'    let count0 = {path}', f'    let count1 = {path}', f'    let count2 = {path}',
                 '    a.len + count0 + count1 + count2', '}']
    return '\n'.join(lines + ['fn main() {}', ''])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    selftest()
    compiler = a.compiler.resolve()
    failed = 0
    for family in ('chain', 'siblings', 'call-path'):
        readings = {n: [] for n in SIZES}
        works = {}
        for n in SIZES:
            work = a.out.resolve() / family / str(n)
            work.mkdir(parents=True, exist_ok=True)
            (work / 'main.lu').write_text(source(n, family))
            works[n] = work
        for round_no in range(ROUNDS):
            # Reverse alternate rounds; do not assign host drift to increasing source size.
            for n in (SIZES if round_no % 2 == 0 else tuple(reversed(SIZES))):
                before = resource.getrusage(resource.RUSAGE_CHILDREN)
                run = subprocess.run([str(compiler), '--emit=fir', 'main.lu'], cwd=works[n],
                                     capture_output=True, timeout=120)
                after = resource.getrusage(resource.RUSAGE_CHILDREN)
                cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
                if run.returncode != 0:
                    print(f'FAIL let-alias-analysis-scaling-{family} n={n} exit={run.returncode} '
                          f'{run.stderr[:200]!r}', flush=True)
                    return 1
                readings[n].append(cpu)
        points = [min(readings[n]) for n in SIZES]
        ok = linear(points)
        print(('PASS' if ok else 'FAIL') + f' let-alias-analysis-scaling-{family} sizes={SIZES} '
              f'min_child_cpu={points} readings={readings} ratio_limit={RATIO_LIMIT}', flush=True)
        failed += not ok
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
