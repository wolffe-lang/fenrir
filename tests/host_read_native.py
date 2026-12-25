#!/usr/bin/env python3
"""The first native host-read slice: `env_args` and `fs_read_text` (`[os.env.argv]`, `[os.host.sigs]`).

The acceptance rows of notes/fn16-native-host-reads.md. Each row is one small program run in its own directory beside
the same fixture files: `data.txt` (`héllo\\nwolf\\n`, 12 bytes), `empty.txt` (no bytes), `bad.txt` (the bytes
ff fe 41 0a, not UTF-8) and the directory `tree/`. A row's answer is its exit status, its standard output and its whole
standard error, empty but for a trap; every answer is what wolf 0.2.42 (`wolf run`) and lupin 0.1.63
(`conform-run --json`, argv as `--argv-hex`) both give, which `--reference` checks.

- `--engine fir` (any host): fenrir's `--emit=fir`, then `fenrir interpret` with the program's arguments after `--`.
  A non-UTF-8 argument is trapped by fenrir's own `env_args` before the program runs (docs/DRIVER.md), so that row's
  answer on this engine names fenrir's own argv index: the row checks that whole trap, with the index fenrir's own
  argv gives it, no program output and no outcome report.
- `--engine native` (Linux x86-64): `fenrir build` through clef and ligature, then the program itself, which must
  give the reference's answer exactly, the argument index included. It adds `text-denied`, a file Linux lets nobody
  read, root included: each of the four tags is then answered once, so a wrong number for any of them is red.
- `--engine asm` (any host), and `--engine native` too, run `still-refused`: a program calling `fs_read_bytes` or
  `fs_read_dir` stays refused by name (F0001), so the slice claims exactly two builtins; and `entries`: `--emit=asm`
  of the text and argument rows calls only host-read entries listed in tests/host_read_entries.json, each with the
  published anchor that gives its prototype.

  host_read_native.py --compiler FENRIR --out DIR [--engine fir|asm|native] [--reference] [--only ROW]

Cost: fourteen small programs, each compiled once and run (or built and run) once; seconds.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / '.wolf-bin'
BUDGET = ['--steps', '100000000', '--bytes', str(1 << 28)]
ENTRIES = Path(__file__).resolve().parent / 'host_read_entries.json'

TEXT_TAGS = ('denied', 'io', 'not_found', 'utf8')


def text_program(path):
    arms = ''.join(f'            {t} => "error {t}",\n' for t in TEXT_TAGS)
    return ('fn tag(path: str) -> str {\n    let t = fs_read_text(path) else |e| {\n        return match e {\n'
            + arms + '        }\n    }\n    "{t.len} [{t}]"\n}\n\n'
            f'fn main() {{\n    print(tag("{path}"))\n}}\n')


# `?` under an inferred row: the callee's row grows by fs_read_text's tags, and main handles them all as one.
PROPAGATED = ('fn load(path: str) -> !str {\n    let t = fs_read_text(path)?\n    t\n}\n\n'
              'fn main() {\n    let a = load("data.txt") else "none"\n    let b = load("missing.txt") else "none"\n'
              '    print("{a.len} {b}")\n}\n')
# `start` is printed before the call, so a trap's row also shows that earlier output is flushed.
ARGS = ('fn main() {\n    print("start")\n    let a = env_args()\n    print("{a.len}")\n'
        '    for x in a { print("[{x}]") }\n}\n')
REFUSED = {
    'fs_read_bytes': 'fn main() {\n    let b = fs_read_bytes("data.txt") else |_| { return }\n    print("{b.len}")\n'
                     '    let n = fs_read_dir("tree") else |_| { return }\n    print("{n.len}")\n}\n',
    'fs_read_dir': 'fn main() {\n    print("{env_args().len}")\n    let n = fs_read_dir("tree") else |_| { return }\n'
                   '    print("{n.len}")\n}\n',
}
# The text's bytes are the process root's ([mem.region.create.3]'s host producers, [abi.native.host.fs_read_text]), so
# they outlive the region the read stands in; the arguments' list is the ambient region's, so it leaves by a copy.
TEXT_OUTWARD = ('fn main() {\n    var keep = ""\n    region r {\n        let t = fs_read_text("data.txt") else |_| { "" }\n'
                '        keep = t\n    }\n    print("{keep.len} [{keep}]")\n}\n')
ARGS_OUTWARD = ('fn main() {\n    var keep = List[str]()\n    region r {\n        let a = env_args()\n'
                '        keep = copy a\n    }\n    print("{keep.len} [{keep[0]}]")\n}\n')
UTF8_TRAP = 'argument {n} is not UTF-8; read it with env_args_bytes()'

# (row, builtin, source, arguments as bytes, status, standard output, the argv index a trap names or None)
ROWS = [
    ('text-ok', 'fs_read_text', text_program('data.txt'), [], 0, '12 [héllo\nwolf\n]\n', None),
    ('text-empty', 'fs_read_text', text_program('empty.txt'), [], 0, '0 []\n', None),
    ('text-missing', 'fs_read_text', text_program('missing.txt'), [], 0, 'error not_found\n', None),
    ('text-utf8', 'fs_read_text', text_program('bad.txt'), [], 0, 'error utf8\n', None),
    ('text-dir', 'fs_read_text', text_program('tree'), [], 0, 'error io\n', None),
    ('text-propagated', 'fs_read_text', PROPAGATED, [], 0, '12 none\n', None),
    ('args', 'env_args', ARGS, [b'one', b'two words'], 0, 'start\n2\n[one]\n[two words]\n', None),
    ('args-none', 'env_args', ARGS, [], 0, 'start\n0\n', None),
    ('args-empty', 'env_args', ARGS, [b'', 'é'.encode()], 0, 'start\n2\n[]\n[é]\n', None),
    ('args-utf8', 'env_args', ARGS, [b'\xff'], 134, 'start\n', 1),
    ('args-utf8-second', 'env_args', ARGS, [b'ok', b'a\xffb'], 134, 'start\n', 2),
    ('text-outward', 'fs_read_text', TEXT_OUTWARD, [], 0, '12 [héllo\nwolf\n]\n', None),
    ('args-outward', 'env_args', ARGS_OUTWARD, [b'one', b'two'], 0, '2 [one]\n', None),
]
# Where lupin 0.1.63 answers otherwise than the specification and wolf, its answer (verdict, output). It serves files
# under the working directory only and declines `text-denied`'s path by name, as `[os.fs.path.domain]` lets it.
LUPIN_DIFFERS = {'text-outward': ('trap(region-fault)', ''), 'text-denied': ('unsupported', '')}
# A write-only kernel setting: Linux refuses its read (EACCES) by its mode bits alone, whoever asks, where a mode 000
# file is readable to root. Only a Linux host has it, so the row belongs to the native engine.
NATIVE_ROWS = [
    ('text-denied', 'fs_read_text', text_program('/proc/sys/vm/drop_caches'), [], 0, 'error denied\n', None),
]


def run(argv, cwd, timeout=300):
    return subprocess.run(argv, cwd=cwd, capture_output=True, timeout=timeout)


def fixture(work, text):
    if work.exists():
        shutil.rmtree(work)
    (work / 'tree').mkdir(parents=True)
    (work / 'data.txt').write_bytes('héllo\nwolf\n'.encode())
    (work / 'empty.txt').write_bytes(b'')
    (work / 'bad.txt').write_bytes(bytes([0xff, 0xfe, 0x41, 0x0a]))
    (work / 'tree' / 'leaf.txt').write_text('x\n')
    (work / 'main.lu').write_text(text)
    return work


def verdict(name, ok, detail):
    print(('PASS' if ok else 'FAIL') + f' host-read-native-{name}' + ('' if ok else f': {detail}'), flush=True)
    return not ok


def trap_line(stderr):
    lines = stderr.decode(errors='replace').splitlines()
    return lines[0] if lines else ''


def trap_text(index):
    """The whole standard error of the argument trap, as both wolf releases measured write it: the kind, then the
    message two spaces in, and no site line."""
    return f'wolf-trap: argument-utf8\n  {UTF8_TRAP.format(n=index)}\n'.encode()


def answer_ok(status, stdout, stderr, row, index):
    """The program's own answer: its status, its output and its whole standard error (empty unless it trapped)."""
    _, _, _, _, want_status, want_out, _ = row
    return (status, stdout, stderr) == (want_status, want_out.encode(), b'' if index is None else trap_text(index))


def reference(out, rows):
    failures = 0
    for row in rows:
        name, _, text, args, _, _, index = row
        work = fixture(out / 'reference' / name, text)
        wolf = run([str(STAGE / 'wolf'), 'run', '--no-cache', 'main.lu', *args], work)
        hexes = [w for a in [b'main.lu', *args] for w in ('--argv-hex', a.hex())]
        lupin = run([str(STAGE / 'lupin'), 'conform-run', '--json', *(hexes if args else []), 'main.lu'], work)
        try:
            seen = json.loads(lupin.stdout)
        except (ValueError, TypeError):
            seen = {}
        said = (seen.get('stdout_inline') or '').encode()
        want = 'exit(0)' if index is None else 'trap(argument-utf8)'
        message = None if index is None else UTF8_TRAP.format(n=index)
        told = seen.get('trap_message') == message and (seen.get('verdict'), said) == (want, row[5].encode())
        if name in LUPIN_DIFFERS:
            told = (seen.get('verdict'), said.decode(errors='replace')) == LUPIN_DIFFERS[name]
        ok = answer_ok(wolf.returncode, wolf.stdout, wolf.stderr, row, index) and told
        failures += verdict(f'reference-{name}', ok, f'wolf {wolf.returncode} {wolf.stdout[:120]!r} '
                            f'{trap_line(wolf.stderr)[:160]!r}; lupin {seen.get("verdict")} {said[:120]!r}')
    return failures


def fir(fenrir, out, rows):
    failures = 0
    for row in rows:
        name, _, text, args, _, _, index = row
        work = fixture(out / 'fir' / name, text)
        lowered = run([str(fenrir), '--emit=fir', 'main.lu'], work)
        if lowered.returncode != 0:
            failures += verdict(f'fir-{name}', False, f'--emit=fir exit {lowered.returncode}: '
                                f'{lowered.stderr.decode(errors="replace").strip()[:240]!r}')
            continue
        (work / 'main.fir').write_bytes(lowered.stdout)
        argv = [str(fenrir).encode(), b'interpret', b'main.fir', *[a.encode() for a in BUDGET],
                b'--report', b'outcome.txt', b'--']
        r = run([*argv, *args], work)
        outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        if index is None:
            ok = answer_ok(r.returncode, r.stdout, r.stderr, row, None) and outcome == 'exit 0\n'
        else:
            # fenrir's own env_args traps first, naming the argument's index in fenrir's own argv; the program's
            # output before the call is not reached, so the program writes nothing.
            own = len(argv) + [i for i, a in enumerate(args) if not utf8(a)][0]
            ok = (r.returncode, r.stdout, r.stderr) == (134, b'', trap_text(own)) and outcome is None
        failures += verdict(f'fir-{name}', ok, f'exit {r.returncode} {outcome!r} {r.stdout[:120]!r} '
                            f'{trap_line(r.stderr)[:160]!r}')
    return failures


def utf8(b):
    try:
        b.decode('utf-8')
        return True
    except UnicodeDecodeError:
        return False


def native(fenrir, out, rows):
    failures = 0
    for row in rows:
        name, _, text, args, _, _, index = row
        work = fixture(out / 'native' / name, text)
        b = run([str(fenrir), 'build', 'main.lu', '-o', 'program'], work)
        if b.returncode != 0 or not (work / 'program').is_file():
            failures += verdict(f'native-{name}', False, f'build exit {b.returncode}: '
                                f'{b.stderr.decode(errors="replace").strip()[:240]!r}')
            continue
        r = run([b'./program', *args], work)
        ok = answer_ok(r.returncode, r.stdout, r.stderr, row, index)
        failures += verdict(f'native-{name}', ok, f'exit {r.returncode} {r.stdout[:120]!r} {trap_line(r.stderr)[:160]!r}')
    return failures


def still_refused(fenrir, out):
    """Every other host read stays refused by name, also in a program that calls a published one first."""
    problems = []
    for name, text in REFUSED.items():
        work = fixture(out / 'still-refused' / name, text)
        want = f'error[F0001]: not yet in fenrir: host builtin `{name}` on the native backend (wolf-lang#1273)'
        for argv in (['build', 'main.lu', '-o', 'program'], ['--emit=asm', 'main.lu']):
            b = run([str(fenrir), *argv], work)
            said = b.stderr.decode(errors='replace')
            if b.returncode != 4 or want not in said or said.count('error[') != 1 or b.stdout \
                    or (work / 'program').exists():
                problems.append(f'{name} {argv[0]} exit {b.returncode} {said.strip()[:200]!r}')
    return verdict('still-refused', not problems, '; '.join(problems)[:600])


def entries(fenrir, out, rows):
    """Every host-read entry the emitted assembly calls is one the table lists with its published anchor."""
    table = json.loads(ENTRIES.read_text())
    listed = {e['symbol']: e for e in table.get('entries', []) if e.get('symbol') and e.get('anchor')}
    builtins = {e['builtin'] for e in listed.values()}
    problems = []
    if builtins != {'env_args', 'fs_read_text'}:
        problems.append(f'the table publishes {sorted(builtins)}, not env_args and fs_read_text')
    for name, _, text, _, _, _, _ in rows:
        work = fixture(out / 'entries' / name, text)
        a = run([str(fenrir), '--emit=asm', 'main.lu'], work)
        if a.returncode != 0:
            problems.append(f'{name}: --emit=asm exit {a.returncode} '
                            f'{a.stderr.decode(errors="replace").strip()[:160]!r}')
            continue
        called = set(re.findall(r'call\s+(__wolf_rt_[A-Za-z0-9_]*(?:env|fs)_[A-Za-z0-9_]*)', a.stdout.decode()))
        if not called or not called <= set(listed):
            problems.append(f'{name}: calls {sorted(called)}, listed {sorted(listed)}')
    return verdict('entries', not problems, '; '.join(problems)[:600])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--compiler', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--engine', choices=('fir', 'asm', 'native'), default='fir')
    ap.add_argument('--reference', action='store_true')
    ap.add_argument('--only')
    a = ap.parse_args()
    fenrir, out = a.compiler.resolve(), a.out.resolve()
    rows = [r for r in ROWS + (NATIVE_ROWS if a.engine == 'native' else []) if a.only in (None, r[0])]
    failures = reference(out, rows) if a.reference else 0
    if a.engine == 'fir':
        failures += fir(fenrir, out, rows)
    if a.engine == 'native':
        failures += native(fenrir, out, rows)
    if a.engine != 'fir':
        failures += still_refused(fenrir, out) + entries(fenrir, out, rows)
    print(f'host-read-native: {len(rows)} rows on {a.engine}, {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
