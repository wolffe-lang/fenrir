#!/usr/bin/env python3
"""The host read side (`[os.host.sigs]`): `env_args`, `fs_read_text`, `fs_read_bytes` and `fs_read_dir`.

Each program runs in its own directory with the same fixture files (`data.txt` holding `héllo\\nwolf\\n`,
`data.bin` holding the bytes 00 ff 41 80, and `tree/` holding `b.txt`, `a.lu`, `C.md` and `sub/`). Each row's
answer is what wolf 0.2.42 (`wolf run --no-cache main.lu ARG...`) and lupin 0.1.63 (`conform-run --json`, the
arguments as `--argv-hex`) both print; `--reference` checks both tools against it.
- On the interpreter (the default): fenrir's `--emit=fir`, then `fenrir interpret` with the program's arguments
  after `--`, prints exactly the answer and exits 0. An error tag is the row's variant, in name order; `env_args`
  answers argv[1..] (`[os.env.argv]`); `fs_read_dir` answers sorted names (`[os.fs.readdir]`).
- With `--native` (Linux): a program that calls only `env_args` and `fs_read_text`, the two whose runtime entries are
  published (`[abi.native.host]`), builds and gives the same answer as an executable. `fenrir build` of the others is
  refused by name at the first call of an unpublished one, exit 4, `error[F0001]: not yet in fenrir: host builtin
  `NAME` on the native backend (wolf-lang#1273)`, and leaves neither an output nor a staging directory.

  host_read.py --compiler FENRIR --out DIR [--native] [--reference]

Cost: eight small programs, each compiled once and interpreted (or built) once; seconds.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / '.wolf-bin'
BUDGET = ['--steps', '100000000', '--bytes', str(1 << 28)]

TAGS = {'text': ('denied', 'io', 'not_found', 'utf8'), 'bytes': ('denied', 'io', 'not_found'),
        'dir': ('denied', 'io', 'not_found', 'utf8')}


def arms(kind):
    return ''.join(f'            {t} => "error {t}",\n' for t in TAGS[kind])


TEXT = ('fn tag(path: str) -> str {\n    let t = fs_read_text(path) else |e| {\n        return match e {\n'
        + arms('text') + '        }\n    }\n    "{t.len} [{t}]"\n}\n\n'
        'fn main() {\n    print(tag("data.txt"))\n    print(tag("missing.txt"))\n    print(tag("data.bin"))\n'
        '    print(tag("tree"))\n}\n')
BYTES = ('fn show(path: str) -> str {\n    let b = fs_read_bytes(path) else |e| {\n        return match e {\n'
         + arms('bytes') + '        }\n    }\n    "{b.len} {b[0]} {b[1]} {b[3]}"\n}\n\n'
         'fn main() {\n    print(show("data.bin"))\n    print(show("missing.bin"))\n}\n')
DIR = ('fn list(path: str) {\n    let names = fs_read_dir(path) else |e| {\n        print(match e {\n'
       + arms('dir').replace('            ', '            ') + '        })\n        return\n    }\n'
       '    print("{names.len}")\n    for n in names { print(n) }\n}\n\n'
       'fn main() {\n    list("tree")\n    list("missing")\n    list("data.txt")\n}\n')
ARGS = 'fn main() {\n    let a = env_args()\n    print("{a.len}")\n    for x in a { print("[{x}]") }\n}\n'
# `?` under an inferred row: the callee's row grows by fs_read_text's tags, and main handles one of them.
PROPAGATED = ('fn load(path: str) -> !str {\n    let t = fs_read_text(path)?\n    t\n}\n\n'
              'fn main() {\n    let a = load("data.txt") else "none"\n    let b = load("missing.txt") else "none"\n'
              '    print("{a.len} {b}")\n}\n')
EMPTY = ('fn main() {\n    let names = fs_read_dir("tree/sub") else |_| { return }\n    print("{names.len}")\n'
         '    let t = fs_read_text("tree/b.txt") else |_| { return }\n    print("[{t}]")\n}\n')

# (name, source, arguments, the answer both references print)
CASES = [
    ('text', TEXT, [], '12 [héllo\nwolf\n]\nerror not_found\nerror utf8\nerror io\n'),
    ('bytes', BYTES, [], '4 0 255 128\nerror not_found\n'),
    ('dir', DIR, [], '4\nC.md\na.lu\nb.txt\nsub\nerror not_found\nerror io\n'),
    ('args', ARGS, ['one', 'two words'], '2\n[one]\n[two words]\n'),
    ('args-none', ARGS, [], '0\n'),
    ('args-empty', ARGS, ['', 'é'], '2\n[]\n[é]\n'),
    ('propagated', PROPAGATED, [], '12 none\n'),
    ('empty', EMPTY, [], '0\n[x\n]\n'),
]
NAMES = {'text': 'fs_read_text', 'bytes': 'fs_read_bytes', 'dir': 'fs_read_dir', 'args': 'env_args',
         'args-none': 'env_args', 'args-empty': 'env_args', 'propagated': 'fs_read_text', 'empty': 'fs_read_dir'}

# The builtins native code calls, through their published runtime entries.
PUBLISHED = ('env_args', 'fs_read_text')


def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def fixture(work, name, text):
    if work.exists():
        shutil.rmtree(work)
    (work / 'tree' / 'sub').mkdir(parents=True)
    (work / 'data.txt').write_bytes('héllo\nwolf\n'.encode())
    (work / 'data.bin').write_bytes(bytes([0, 255, 65, 128]))
    for leaf in ('b.txt', 'a.lu', 'C.md'):
        (work / 'tree' / leaf).write_text('x\n')
    (work / 'main.lu').write_text(text)
    return work


def verdict(name, ok, detail):
    print(('PASS' if ok else 'FAIL') + f' host-read-{name}' + ('' if ok else f': {detail}'), flush=True)
    return not ok


def reference(out):
    failures = 0
    for name, text, args, answer in CASES:
        work = fixture(out / 'reference' / name, name, text)
        wolf = run([STAGE / 'wolf', 'run', '--no-cache', 'main.lu', *args], work)
        hexes = [w for a in ['main.lu', *args] for w in ('--argv-hex', a.encode().hex())]
        lupin = run([STAGE / 'lupin', 'conform-run', '--json', *(hexes if args else []), 'main.lu'], work)
        try:
            seen = json.loads(lupin.stdout)
        except (ValueError, TypeError):
            seen = {}
        said = seen.get('stdout_inline') or ''
        ok = wolf.returncode == 0 and wolf.stdout.decode() == answer and seen.get('verdict') == 'exit(0)' and said == answer
        failures += verdict(f'reference-{name}', ok, f'wolf {wolf.returncode} {wolf.stdout[:160]!r} '
                            f'{wolf.stderr[:120]!r}; lupin {seen.get("verdict")} {said[:160]!r}')
    return failures


def interpreter(fenrir, out):
    failures = 0
    for name, text, args, answer in CASES:
        work = fixture(out / 'interpreter' / name, name, text)
        fir = run([fenrir, '--emit=fir', 'main.lu'], work)
        if fir.returncode != 0:
            failures += verdict(name, False, f'--emit=fir exit {fir.returncode}: {fir.stderr.decode(errors="replace").strip()[:240]!r}')
            continue
        (work / 'main.fir').write_bytes(fir.stdout)
        r = run([fenrir, 'interpret', 'main.fir', *BUDGET, '--report', 'outcome.txt', '--', *args], work)
        outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == answer
        failures += verdict(name, ok, f'exit {r.returncode} {outcome!r} {r.stdout[:160]!r} {r.stderr[:160]!r}, wanted {answer!r}')
    return failures


def native(fenrir, out):
    failures = 0
    for name, text, args, answer in CASES:
        work = fixture(out / 'native' / name, name, text)
        b = run([fenrir, 'build', 'main.lu', '-o', 'program'], work)
        said = b.stderr.decode(errors='replace')
        if NAMES[name] in PUBLISHED:
            built = b.returncode == 0 and (work / 'program').is_file()
            r = run(['./program', *args], work) if built else None
            ok = built and (r.returncode, r.stdout.decode(errors='replace'), r.stderr) == (0, answer, b'')
            failures += verdict(f'native-{name}', ok, f'build exit {b.returncode} {said.strip()[:240]!r}'
                                + (f'; exit {r.returncode} {r.stdout[:160]!r} {r.stderr[:120]!r}' if built else ''))
            continue
        want = f'error[F0001]: not yet in fenrir: host builtin `{NAMES[name]}` on the native backend (wolf-lang#1273)'
        left = [p.name for p in work.iterdir() if p.name in ('program', 'program.fenrir-build')]
        ok = b.returncode == 4 and want in said and said.count('error[') == 1 and not left
        failures += verdict(f'native-{name}', ok, f'exit {b.returncode} {said.strip()[:240]!r}, left {left}')
    return failures


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--compiler', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--native', action='store_true')
    ap.add_argument('--reference', action='store_true')
    a = ap.parse_args()
    fenrir, out = a.compiler.resolve(), a.out.resolve()
    failures = reference(out) if a.reference else 0
    failures += native(fenrir, out) if a.native else interpreter(fenrir, out)
    print(f'host-read: {len(CASES)} rows {"natively" if a.native else "on the interpreter"}, {failures} failed', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
