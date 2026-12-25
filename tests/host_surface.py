#!/usr/bin/env python3
"""The host builtins fenrir's own drivers call, beside the four of tests/host_read.py (`[os.host.sigs]`).

fenrir compiles its whole own source but for these: a program calls each, provokes its outcomes, and prints one line
an outcome, `ok`, the answer or the tag. Each program runs in a fresh directory beside `data.txt` (`héllo\\nwolf\\n`,
12 bytes) and `tree/leaf.txt`. The answers are the specification's, and `--reference` holds wolf 0.2.42 and lupin
0.1.63 to them; where lupin answers otherwise the row records its answer.

- `--engine fir` (any host): `--emit=fir`, then `fenrir interpret`, which calls the same builtins of the runtime its
  own build links.
- `--engine native` (Linux x86-64): `fenrir build`, then the program, which must give the same answer. Red while the
  runtime publishes no entry for these builtins (wolf-lang#1273): each build stops with F0001 at the first call.
- `--engine refused` (any host): each program is refused by name, F0001, exit 4, with nothing left behind: what native
  commands answer until those entries are published.

  host_surface.py --compiler FENRIR --out DIR [--engine fir|native|refused] [--reference] [--only ROW]

Cost: one small program a row, each compiled once and run once; seconds.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / '.wolf-bin'
SPEC = STAGE / 'reference/spec/11-os.md'
BUDGET = ['--steps', '100000000', '--bytes', str(1 << 28)]
# The builtins these rows add to the core, in the core prelude's order.
SURFACE = ('env_get', 'env_set', 'fs_open', 'fs_read_chunk', 'fs_close', 'fs_create', 'fs_write_bytes', 'fs_create_dir',
           'fs_remove', 'fs_remove_dir', 'fs_rename', 'os_spawn_fds', 'os_wait_status')
KNOWN = ('fs_read_text',)


def signatures():
    """name -> (parameter types, ok type, tags), from the specification's table."""
    found = {}
    for line in SPEC.read_text().splitlines():
        m = re.match(r'^(\w+)\(([^)]*)\) -> (.+?) ! \{([^}]*)\}$', line)
        if m and m.group(1) in SURFACE + KNOWN:
            found.setdefault(m.group(1), ([p.strip() for p in m.group(2).split(',')], m.group(3),
                                          [t.strip() for t in m.group(4).split(',')]))
    return found


def program(body):
    """`body` with a printer `t_NAME` for each builtin it names so: `ok`, the answer, a list's length, or the tag."""
    text = ''
    for name, (params, ok, tags) in signatures().items():
        if 't_' + name + '(' not in body:
            continue
        given = ', '.join(f'a{i}: {p}' for i, p in enumerate(params))
        call = f'{name}({", ".join(f"a{i}" for i in range(len(params)))})'
        arms = ''.join(f'            {t} => "{t}",\n' for t in tags)
        keep, answer = ('', '"ok"') if ok == '()' else ('let v = ', '"{v.len}"' if ok.startswith('List') else '"{v}"')
        text += (f'fn t_{name}({given}) -> str {{\n    {keep}{call} else |e| {{\n        return match e {{\n{arms}'
                 f'        }}\n    }}\n    {answer}\n}}\n\n')
    return text + 'fn main() {\n' + ''.join('    ' + line + '\n' for line in body.strip().splitlines()) + '}\n'


# (row, the program's main, its standard output)
ROWS = [
    ('env', '''
print(t_env_get("FENRIR_ROW"))
print(t_env_get("FENRIR_ROW_ABSENT"))
print(t_env_get("FENRIR_ROW_BYTES"))
print(t_env_set("FENRIR_ROW", "two words"))
print(t_env_get("FENRIR_ROW"))
print(t_env_set("", "x"))
print(t_env_set("A=B", "x"))
''', 'héllo\nmissing\nutf8\nok\ntwo words\ninvalid\ninvalid\n'),
    ('handles', '''
let fd = fs_open("data.txt") else |_| { print("no open"); return }
print("{fd}")
print(t_fs_read_chunk(fd, 5))
print(t_fs_read_chunk(fd, 100))
print(t_fs_read_chunk(fd, 100))
print(t_fs_close(fd))
print(t_fs_close(fd))
print(t_fs_read_chunk(fd, 1))
print(t_fs_close(0))
print(t_fs_open("missing.txt"))
''', '3\n5\n7\neof\nok\nio\nio\nio\nnot_found\n'),
    ('chunk-bytes', '''
let fd = fs_open("data.txt") else |_| { return }
defer fs_close(fd) else |_| {}
let b = fs_read_chunk(fd, 4) else |_| { return }
print("{b[0]} {b[1]} {b[2]} {b[3]}")
''', '104 195 169 108\n'),
    ('create', '''
let fd = fs_create("new.txt") else |_| { print("no create"); return }
print("{fd}")
print(t_fs_close(fd))
let made = t_fs_read_text("new.txt")
print("[{made}]")
let again = fs_create("data.txt") else |_| { print("no create"); return }
print("{again}")
print(t_fs_close(again))
let emptied = t_fs_read_text("data.txt")
print("[{emptied}]")
print(t_fs_create("absent/new.txt"))
''', '3\nok\n[]\n4\nok\n[]\nio\n'),
    ('write', '''
print(t_fs_write_bytes("out.bin", "wolf".bytes()))
print(t_fs_read_text("out.bin"))
print(t_fs_write_bytes("out.bin", "é".bytes()))
print(t_fs_read_text("out.bin"))
print(t_fs_write_bytes("absent/out.bin", "x".bytes()))
print(t_fs_write_bytes("tree", "x".bytes()))
''', 'ok\nwolf\nok\né\nnot_found\nio\n'),
    ('directories', '''
print(t_fs_create_dir("made"))
print(t_fs_create_dir("made"))
print(t_fs_create_dir("absent/made"))
print(t_fs_remove_dir("made"))
print(t_fs_remove_dir("made"))
print(t_fs_remove_dir("tree"))
''', 'ok\nexists\nnot_found\nok\nnot_found\nio\n'),
    ('remove', '''
print(t_fs_remove("data.txt"))
print(t_fs_remove("data.txt"))
print(t_fs_read_text("data.txt"))
''', 'ok\nnot_found\nnot_found\n'),
    ('rename', '''
print(t_fs_rename("data.txt", "moved.txt"))
print(t_fs_read_text("data.txt"))
print(t_fs_rename("moved.txt", "tree/leaf.txt"))
print(t_fs_read_text("tree/leaf.txt"))
print(t_fs_rename("absent", "x"))
''', 'ok\nnot_found\nok\nhéllo\nwolf\n\nnot_found\n'),
    ('spawn-status', '''
print("start")
let a = os_spawn_fds("/bin/sh", ["-c", "echo child; exit 7"], List[int]()) else |_| { print("no spawn"); return }
print(t_os_wait_status(a))
print(t_os_wait_status(a))
let b = os_spawn_fds("/bin/sh", ["-c", "kill -9 $$"], List[int]()) else |_| { print("no spawn"); return }
print(t_os_wait_status(b))
''', 'start\nchild\n7\nio\n-9\n'),
    ('spawn-map', '''
let log = fs_create("log.txt") else |_| { return }
let a = os_spawn_fds("/bin/sh", ["-c", "cat; echo to-the-file"], [1, log]) else |_| { print("no spawn"); return }
print(t_os_wait_status(a))
print(t_fs_close(log))
print(t_fs_read_text("log.txt"))
''', '0\nok\nto-the-file\n\n'),
    ('spawn-env', '''
print(t_env_set("FENRIR_ROW", "handed down"))
let a = os_spawn_fds("/bin/sh", ["-c", "echo $FENRIR_ROW"], List[int]()) else |_| { print("no spawn"); return }
print(t_os_wait_status(a))
''', 'ok\nhanded down\n0\n'),
    ('spawn-tags', '''
print(t_os_spawn_fds("./absent", List[str](), List[int]()))
print(t_os_spawn_fds("./data.txt", List[str](), List[int]()))
print(t_os_spawn_fds("/bin/sh", ["-c", "exit 0"], [1]))
print(t_os_spawn_fds("/bin/sh", ["-c", "exit 0"], [1, 99]))
print(t_os_wait_status(99))
''', 'not_found\ndenied\ninvalid\nio\nio\n'),
]
# lupin's record is of the program alone: `conform-run` hands it no environment of the caller's, and a child writes to
# lupin's own standard output, before the record, never into it.
LUPIN_DIFFERS = {
    'env': ('exit(0)', 'missing\nmissing\nmissing\nok\ntwo words\ninvalid\ninvalid\n'),
    'spawn-status': ('exit(0)', 'start\n7\nio\n-9\n'),
    'spawn-env': ('exit(0)', 'ok\n0\n'),
}
ENV = {b'FENRIR_ROW': 'héllo'.encode(), b'FENRIR_ROW_BYTES': b'\xff\xfe'}


def run(argv, cwd, timeout=120):
    env = {k: v for k, v in os.environb.items() if not k.startswith(b'FENRIR_') or k == b'FENRIR_TOOLCHAIN'}
    env.update(ENV)
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout, env=env,
                          stdin=subprocess.DEVNULL)


def fixture(work, text):
    if work.exists():
        shutil.rmtree(work)
    (work / 'tree').mkdir(parents=True)
    (work / 'data.txt').write_bytes('héllo\nwolf\n'.encode())
    (work / 'tree' / 'leaf.txt').write_text('x\n')
    (work / 'main.lu').write_text(text)
    return work


def verdict(name, ok, detail):
    print(('PASS' if ok else 'FAIL') + f' host-surface-{name}' + ('' if ok else f': {detail}'), flush=True)
    return not ok


def shown(r):
    return f'exit {r.returncode} {r.stdout[:200]!r} {r.stderr[:200]!r}'


def reference(out, rows, wolf, lupin):
    failures = 0
    for name, body, answer in rows:
        w = run([wolf, 'run', '--no-cache', 'main.lu'], fixture(out / 'wolf' / name, program(body)))
        failures += verdict(f'wolf-{name}', (w.returncode, w.stdout, w.stderr) == (0, answer.encode(), b''), shown(w))
        r = run([lupin, 'conform-run', '--json', 'main.lu'], fixture(out / 'lupin' / name, program(body)))
        try:
            seen = json.loads(r.stdout.splitlines()[-1])
        except (ValueError, IndexError):
            seen = {}
        said = (seen.get('verdict'), seen.get('stdout_inline') or '')
        failures += verdict(f'lupin-{name}', said == LUPIN_DIFFERS.get(name, ('exit(0)', answer)), f'{said!r}')
    return failures


def fir(fenrir, out, rows):
    failures = 0
    for name, body, answer in rows:
        work = fixture(out / 'fir' / name, program(body))
        lowered = run([fenrir, '--emit=fir', 'main.lu'], work)
        if lowered.returncode != 0:
            failures += verdict(f'fir-{name}', False, '--emit=fir ' + shown(lowered))
            continue
        (work / 'main.fir').write_bytes(lowered.stdout)
        r = run([fenrir, 'interpret', 'main.fir', *BUDGET, '--report', 'outcome.txt'], work)
        outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        ok = (r.returncode, r.stdout, r.stderr, outcome) == (0, answer.encode(), b'', 'exit 0\n')
        failures += verdict(f'fir-{name}', ok, f'{shown(r)} {outcome!r}')
    return failures


def native(fenrir, out, rows):
    failures = 0
    for name, body, answer in rows:
        work = fixture(out / 'native' / name, program(body))
        b = run([fenrir, 'build', 'main.lu', '-o', 'program'], work)
        if b.returncode != 0:
            failures += verdict(f'native-{name}', False, 'build ' + shown(b))
            continue
        r = run(['./program'], work)
        failures += verdict(f'native-{name}', (r.returncode, r.stdout, r.stderr) == (0, answer.encode(), b''), shown(r))
    return failures


def refused(fenrir, out, rows):
    failures = 0
    for name, body, _ in rows:
        work = fixture(out / 'refused' / name, program(body))
        b = run([fenrir, 'build', 'main.lu', '-o', 'program'], work)
        said = b.stderr.decode(errors='replace')
        named = re.findall(r'error\[F0001\]: not yet in fenrir: host builtin `(\w+)` on the native backend '
                           r'\(wolf-lang#1273\)', said)
        left = [p.name for p in work.iterdir() if p.name.startswith('program')]
        ok = b.returncode == 4 and len(named) == 1 and named[0] in SURFACE and said.count('error[') == 1 and not left
        failures += verdict(f'refused-{name}', ok, f'{shown(b)}, left {left}')
    return failures


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--compiler', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--engine', choices=('fir', 'native', 'refused'))
    ap.add_argument('--reference', action='store_true')
    ap.add_argument('--wolf', type=Path, default=STAGE / 'wolf')
    ap.add_argument('--lupin', type=Path, default=STAGE / 'lupin')
    ap.add_argument('--only')
    a = ap.parse_args()
    out = a.out.resolve()
    unknown = [n for n in SURFACE if n not in signatures()]
    uncalled = [n for n in SURFACE if not any(re.search(rf'\b(t_)?{n}\(', body) for _, body, _ in ROWS)]
    if unknown or uncalled:
        print(f'FAIL host-surface-table: not in the specification {unknown}, in no row {uncalled}')
        return 1
    rows = [r for r in ROWS if a.only in (None, r[0])]
    failures = reference(out, rows, a.wolf.resolve(), a.lupin.resolve()) if a.reference else 0
    if a.engine:
        failures += {'fir': fir, 'native': native, 'refused': refused}[a.engine](a.compiler.resolve(), out, rows)
    print(f'host-surface: {len(rows)} rows, {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
