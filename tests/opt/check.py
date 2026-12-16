#!/usr/bin/env python3
"""The FIR optimizer: deterministic work, output parity and manager fault probes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
COMPILER = ROOT / 'target/fenrir'
COUNTERS = 'runs instructions blocks visits queries hits answers leaves edits commits caps scans bodies scanned sites edges checked updates rescanned subtracted'.split()
SIZES = (64, 128, 256)


def program(directory, row, size):
    directory.mkdir()
    path = directory / 'main.lu'
    helper = 'fn helper() -> bool { true }\n'
    loop = 'var k = 0\nwhile k < 2 {\n' + 'print("{!helper()}")\n' * 12 + 'k += 1\n}\n'
    if row in ('S1', 'S7'):
        text = helper + ''.join(f'fn f{i}() {{\n{loop}}}\n' for i in range(size))
        main = ''.join(f'f{i}()\n' for i in range(size))
    elif row in ('S2', 'S3'):
        chain = [f'fn f{i}() -> bool {{ f{i+1}() }}\n' for i in range(size-1)]
        chain.append(f'fn f{size-1}() -> bool {{ true }}\n')
        text = ''.join(chain if row == 'S2' else reversed(chain))
        main = 'print("{!f0()}")\n'
    elif row == 'S4':
        text = helper
        main = ''.join(f'var k{i} = 0\nwhile k{i} < 2 {{\nif !helper() {{ break }}\nk{i} += 1\n}}\n'
                       for i in range(size))
    elif row == 'S5':
        text = ''.join(f'fn f{i}() -> bool {{ true }}\n' for i in range(size))
        main = ''.join(f'print("{{!f{i}()}}")\n' for i in range(size))
    else:
        # Exactly 256 loop functions and one shared helper at every module count.
        (directory / 'libh').mkdir()
        (directory / 'libh/h.lu').write_text('pub ' + helper)
        text = ''.join(f'use unit{i}\n' for i in range(size))
        body = loop.replace('helper()', 'libh.helper()')
        for i in range(size):
            unit = directory / f'unit{i}'
            unit.mkdir()
            (unit / 'f.lu').write_text('use libh\n' + ''.join(
                f'pub fn f{j}() {{\n{body}}}\n' for j in range(i, SIZES[-1], size)))
        main = ''.join(f'unit{i % size}.f{i}()\n' for i in range(SIZES[-1]))
    path.write_text(text + 'fn main() {\n' + main + '}\n')
    return path


def invoke(source, mode):
    env = dict(os.environ, FENRIR_OPT=mode, FENRIR_OPT_STATS='1' if mode else '')
    started = time.monotonic()
    p = subprocess.run([COMPILER, '--emit=fir', source], capture_output=True, env=env, timeout=45)
    elapsed = time.monotonic() - started
    assert p.returncode == 0, (source, mode, p.returncode, p.stderr[:1000])
    if not mode:
        assert not p.stderr, p.stderr
        return p.stdout, {}, elapsed
    words = p.stderr.decode().split()
    assert words[:3] == ['OPT', 'phase=1', 'pass=fold-not'], f'{source} missing optimizer statistics: {p.stderr!r}'
    work = {k: int(v) for k, v in (item.split('=') for item in words[3:])}
    assert 'scans' in work, f'{source}: missing direct-call census counters'
    assert list(work) == COUNTERS and len(words) == 3 + len(COUNTERS), words
    assert all(x >= 0 for x in work.values()), work
    n = work['instructions']
    assert n == sum(int(line.split()[-1]) for line in p.stdout.splitlines() if line.startswith(b'block '))
    assert work['runs'] == p.stdout.count(b'\nfunction ') and work['visits'] == 2*n, work
    assert work['blocks'] == p.stdout.count(b'\nblock '), work
    assert work['queries'] == work['runs'] + p.stdout.count(b'\ncall 2 '), work
    assert work['answers'] + work['hits'] == work['queries'] - work['runs'], work
    assert work['leaves'] <= work['answers'] and work['edits'] <= n and work['commits'] <= work['runs'], work
    # Independent census from canonical FIR. A value edit cannot refresh it.
    caller, edges = -1, set()
    for line in p.stdout.splitlines():
        if line.startswith(b'function '):
            caller += 1
        elif line.startswith(b'call '):
            edges.add((caller, int(line.split()[4])))
    assert (work['scans'], work['bodies'], work['scanned']) == (1, caller + 1, n), work
    assert (work['sites'], work['edges']) == (p.stdout.count(b'\ncall '), len(edges)), work
    assert work['checked'] == work['updates'] == work['rescanned'] == work['subtracted'] == 0, work
    return p.stdout, work, elapsed


def scaling(base):
    results = {}
    exe = probes(base)
    for row in ('S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7'):
        previous = None
        for size in SIZES:
            source = program(base / f'{row}-{size}', row, size)
            fir, work, elapsed = invoke(source, 'on')
            assert invoke(source, 'fresh')[0] == fir, (row, size, 'fresh')
            if row not in ('S2', 'S3'):
                assert work['edits'] >= size, (row, size, work)
            snapshot = source.with_suffix('.fir')
            snapshot.write_bytes(fir)
            replay = subprocess.run([exe, snapshot], capture_output=True, check=True, timeout=30)
            changes = tuple(map(int, replay.stdout.split()))
            f, n, c = work['runs'], work['instructions'], work['sites']
            assert changes == (1, n, 2*f, c, c, n + f), (row, size, 'census replay', changes, work)
            work.update(zip(('replay_scans', 'replay_visits', 'replay_updates', 'replay_rescanned', 'replay_subtracted', 'replay_checked'), changes))
            print('fold-not', row, size, json.dumps(work), f'wall={elapsed:.6f}', flush=True)
            if previous:
                # Keep the compiler's own gate independent of the stress
                # replay: a cheap replay cannot mask a costly optimizer.
                for group in (COUNTERS, tuple(k for k in work if k.startswith('replay_'))):
                    assert 2 * sum(work[k] for k in group) <= 5 * sum(previous[k] for k in group), (row, size, group)
                for key, value in work.items():
                    assert value * 4 <= 9 * previous[key], (row, size, 'fold-not', key, previous, work)
                assert 2*sum(work.values()) <= 5*sum(previous.values()), (row, size, 'total')
                if row == 'S6':
                    assert work['instructions'] == previous['instructions'], (row, size, 'N moved')
            if row == 'S3':
                other = results['S2', size]
                for key, value in work.items():
                    assert 20 * abs(other[key]-value) <= max(other[key], value), (row, size, key, other, work)
            previous = results[row, size] = work
        if row != 'S6':
            # The non-scaling component of total work, extrapolated from
            # the first doubling, must be below a tenth at the first size.
            small, medium = (sum(results[row, n][k] for k in COUNTERS) for n in SIZES[:2])
            assert 10 * (2 * small - medium) < small, (row, 'fixed overhead', small, medium)
    print('PASS optimizer scaling S1-S7')
    return exe


def behavior(base):
    source = base / 'fixture.lu'
    source.write_text('fn leaf() -> bool { true }\nfn forward() -> bool { leaf() }\n'
                      'fn effect() -> bool { print("7")\nfalse }\n'
                      'fn main() {\nprint("{!false}")\nprint("{!forward()}")\nprint("{!forward()}")\nprint("{!effect()}")\n}\n')
    plain = invoke(source, '')[0]
    optimized, work, _ = invoke(source, 'on')
    assert work['edits'] == 3 and work['hits'] and work['commits'] == 1, work
    assert plain.count(b'\nnot 2 ') == 4 and optimized.count(b'\nnot 2 ') == 1
    assert invoke(source, 'on')[:2] == (optimized, work)
    assert invoke(source, 'verify')[:2] == (optimized, work)
    assert invoke(source, 'fresh')[0] == optimized
    assemblies = []
    for mode in ('', 'on', 'fresh', 'verify'):
        env = dict(os.environ, FENRIR_OPT=mode, FENRIR_OPT_STATS='', FENRIR_TOOLCHAIN=str(ROOT / '.wolf-bin'))
        asm = subprocess.run([COMPILER, '--emit=asm', source], capture_output=True, env=env, timeout=20, check=True)
        assert not asm.stderr, asm.stderr
        assemblies.append(asm.stdout)
        if sys.platform == 'linux' and mode in ('', 'verify'):
            run = subprocess.run([COMPILER, 'run', source], capture_output=True, env=env, timeout=120, check=True)
            assert (run.stdout, run.stderr) == (b'true\nfalse\nfalse\n7\ntrue\n', b''), run
            print('PASS optimizer native execution', mode or 'off')
    assert assemblies[0] != assemblies[1] == assemblies[2] == assemblies[3]
    for code in (plain, optimized):
        path = base / 'fixture.fir'
        path.write_bytes(code)
        report = base / 'outcome'
        run = subprocess.run([COMPILER, 'interpret', path, '--steps', '1000', '--bytes', '1048576', '--report', report],
                             capture_output=True, timeout=10)
        assert (run.returncode, run.stdout, run.stderr) == (0, b'true\nfalse\nfalse\n7\ntrue\n', b''), run
        assert report.read_text() == 'exit 0\n'
    source.write_text('fn main() {\n' + 'print("{!true}")\n' * 4097 + '}\n')
    capped, work, _ = invoke(source, 'verify')
    assert work['edits'] == 4096 and work['caps'] == 1 and capped.count(b'\nnot 2 ') == 1, work
    print('PASS optimizer behavior, oracle, cap')


def probes(base):
    src = base / 'probe'
    for name in ('opt', 'fir', 'sem'):
        shutil.copytree(ROOT / 'src' / name, src / name)
    shutil.copyfile(ROOT / 'tests/opt/probes.lu', src / 'opt/probes.lu')
    shutil.copyfile(ROOT / 'tests/opt/census.lu', src / 'opt/census_probes.lu')
    (src / 'main.lu').write_text('''use opt
fn main() -> int {
    let args = env_args()
    if args.len == 1 { return opt.replay(args[0]) }
    if args.len == 2 && args[0] == "commit" { return opt.commit_probe(args[1] == "oracle") }
    if args.len == 2 { return opt.graph_probes() }
    opt.probes()
}
''')
    exe = base / 'probes'
    env = dict(os.environ, WOLF_STD=str(ROOT / '.wolf-bin/std'), WOLF_RT_LIB=str(ROOT / '.wolf-bin/libwolf_rt.a'))
    subprocess.run([ROOT / '.wolf-bin/wolf', 'build', '--no-cache', '--deny-warnings', src / 'main.lu', '-o', exe],
                   check=True, env=env, timeout=120)
    subprocess.run([exe], check=True, timeout=10)
    print('PASS optimizer manager probes')
    failures = []
    for case in ('work', 'oracle'):
        result = subprocess.run([exe, 'commit', case], text=True, capture_output=True, timeout=10)
        name = f'census-commit-{case}'
        if result.returncode:
            failures.append(name)
            print(f'FAIL {name} exit={result.returncode} {result.stdout.strip()} {result.stderr.strip()}'.rstrip(), flush=True)
        else:
            print(f'PASS {name} {result.stdout.strip()}'.rstrip(), flush=True)
    if failures:
        sys.exit(1)
    return exe


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=ROOT / 'target', prefix='optimizer-') as workdir:
        workdir = Path(workdir)
        exe = scaling(workdir)
        behavior(workdir)
        graph = subprocess.run([exe, 'graph', 'edits'], timeout=10)
        if graph.returncode == 35:
            sys.exit('FAIL census-redirect: wrong incoming count or outgoing edge after redirect 1 -> 2')
        graph.check_returncode()
        print('PASS census-redirect, duplicates, recursive calls, additions, removals and oracle faults')
