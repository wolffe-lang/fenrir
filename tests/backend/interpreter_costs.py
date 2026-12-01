#!/usr/bin/env python3
"""The interpreter's costs report: `--costs OUTPUT` beside the one-line outcome (docs/FIR.md).

`fenrir interpret FILE --steps N --bytes N --report OUTCOME --costs COSTS` writes COSTS as exactly two lines,
`steps S` and `bytes B`: the steps the run consumed and the logical bytes its ledger charged. The outcome record is
unchanged, so no reader of `--report` changes. `--costs` naming the input, the report or nothing is refused like any
other malformed command.

  interpreter_costs.py --compiler FENRIR --out DIR
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys

SOURCE = 'fn main() {\n    var xs = [1, 2, 3]\n    (mut xs).push(4)\n    print("{xs.len}")\n}\n'


def run(argv, cwd):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=120)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    work = a.out.resolve() / 'costs'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'main.lu').write_text(SOURCE)
    fenrir = a.compiler.resolve()
    fir = run([fenrir, '--emit=fir', 'main.lu'], work)
    (work / 'main.fir').write_bytes(fir.stdout)
    budget = ['--steps', '1000000', '--bytes', str(16 << 20)]
    failures = 0

    def check(name, ok, detail=''):
        nonlocal failures
        print(('PASS' if ok else 'FAIL') + f' costs-{name}' + ('' if ok else f': {detail}'), flush=True)
        failures += not ok

    plain = run([fenrir, 'interpret', 'main.fir', *budget, '--report', 'plain.txt'], work)
    seen = []
    for i in (1, 2):
        r = run([fenrir, 'interpret', 'main.fir', *budget, '--report', f'report{i}.txt', '--costs', f'costs{i}.txt'], work)
        text = (work / f'costs{i}.txt').read_text() if (work / f'costs{i}.txt').is_file() else None
        seen.append((r, text))
    r, text = seen[0]
    m = re.fullmatch(r'steps (\d+)\nbytes (\d+)\n', text or '')
    check('shape', r.returncode == 0 and m is not None and int(m.group(1)) > 0 and int(m.group(2)) > 0,
          f'exit {r.returncode} {text!r} {r.stderr[:160]!r}')
    check('stable', seen[0][1] is not None and seen[0][1] == seen[1][1], f'{seen[0][1]!r} then {seen[1][1]!r}')
    report = (work / 'report1.txt').read_text() if (work / 'report1.txt').is_file() else None
    check('report-unchanged', plain.returncode == 0 and r.stdout == plain.stdout
          and report == (work / 'plain.txt').read_text() == 'exit 0\n', f'{report!r}')
    for name, target in (('names-the-input', 'main.fir'), ('names-the-report', 'report3.txt'), ('names-nothing', '')):
        bad = run([fenrir, 'interpret', 'main.fir', *budget, '--report', 'report3.txt', '--costs', target], work)
        check(f'refused-{name}', bad.returncode == 2 and b'FIR_LIMIT usage' in bad.stderr,
              f'exit {bad.returncode} {bad.stderr[:160]!r}')
    print(f'costs: {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
