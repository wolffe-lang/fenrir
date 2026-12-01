#!/usr/bin/env python3
"""Standalone entries ([conf.directive.standalone]): which `.lu` files beside an entry join its module.

Every `.lu` file in a directory is a member of that directory's module except a standalone entry. A file is a
standalone entry when:
- its leading `//!` block has `member: false`, or both `check:` and `phase:`;
- it announces script mode with a `#!` first line or a `pkg { … }` frontmatter block; or
- its name ends `_test.lu`.

A byte order mark at the very start of a file is stripped first (D74, `[gram.lex.source]`), so it hides nothing.

No row has a `pkg { … }` frontmatter sibling. The released tools disagree on it: for an entry beside a file that
begins `pkg {`, lupin 0.1.63 runs the entry alone, and wolf 0.2.42 compiles the sibling into the module and refuses
it (E0203 at its first line). The specification names the frontmatter but gives it no syntax.

Two kinds of rows:
- `reader` rows hold fenrir's corpus reader (`tools/differlib.py` `corpus_rows`) to the clause: which files it
  calls members.
- `entry` rows hold fenrir itself. Each compiles `main.lu`, an entry, beside one sibling, and runs it on an engine.
  The answer is the one wolf 0.2.42 and lupin 0.1.63 both give for the same directory, rechecked by `--reference`.
  Every sibling that is an entry declares its own `main`, so a sibling wrongly made a member could not compile with
  `main.lu` (E0302).
  - The `member` row is the control. Its sibling is a plain member, so the program is a module of several files,
    which fenrir refuses with F0001 until it compiles several-file modules. That refusal is its expectation here.

  standalone.py check --compiler FENRIR --engine interpreter|native --out DIR [--reference]
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from differlib import corpus_rows  # noqa: E402

BOM = '﻿'
MAIN = '//! check: run(exit=0, stdout="main")\n//! phase: run\nfn main() {\n    print("main")\n}\n'
OWN_MAIN = 'fn main() {\n    print("sibling")\n}\n'

# (name, sibling file name, sibling text, fenrir's expectation: 'run' or ['F0001', line, column])
ENTRY_ROWS = [
    ('bom-sibling', 'b.lu', BOM + '//! check: run(exit=0, stdout="sibling")\n//! phase: run\n' + OWN_MAIN, 'run'),
    ('script-sibling', 's.lu', '#!/usr/bin/env -S wolf run\n' + OWN_MAIN, 'run'),
    ('test-name-sibling', 'x_test.lu', OWN_MAIN, 'run'),
    ('member-false-sibling', 'f.lu', '//! member: false\n' + OWN_MAIN, 'run'),
    ('member', 'helper.lu', 'fn helper() -> int {\n    1\n}\n', ['F0001', 1, 1]),
]

# The named entry may itself begin with a byte order mark.
BOM_NAMED = BOM + MAIN

# (name, file name, text, member?) for the reader rows: each file sits beside an entry in one directory.
READER_ROWS = [
    ('bom-entry', 'b.lu', BOM + '//! check: run(exit=0)\n//! phase: run\n' + OWN_MAIN, False),
    ('shebang-entry', 's.lu', '#!/usr/bin/env -S wolf run\n//! check: run(exit=0)\n//! phase: run\n' + OWN_MAIN, False),
    ('script', 'p.lu', '#!/usr/bin/env -S wolf run\n' + OWN_MAIN, False),
    ('test-name', 'x_test.lu', OWN_MAIN, False),
    ('member-false', 'f.lu', '//! member: false\n' + OWN_MAIN, False),
    ('plain', 'helper.lu', 'fn helper() -> int {\n    1\n}\n', True),
    ('member-true', 'h.lu', '//! member: true\nfn other() -> int {\n    2\n}\n', True),
]


def run(argv, cwd, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout)


def tree(out, name, files):
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob('*.lu'):
        old.unlink()
    for file_name, text in files.items():
        (work / file_name).write_bytes(text.encode())
    return work


def entry_trees(out):
    for name, sibling, text, expect in ENTRY_ROWS:
        yield name, tree(out, name, {'main.lu': MAIN, sibling: text}), 'main\n', expect
    yield 'bom-named', tree(out, 'bom-named', {'main.lu': BOM_NAMED}), 'main\n', 'run'


def reader(out):
    failures = 0
    for name, file_name, text, member in READER_ROWS:
        corpus = out / 'reader' / name / 'corpus'
        work = tree(corpus, 't', {'main.lu': MAIN, file_name: text})
        rows = {row['file']: row for row in corpus_rows(corpus)}
        seen = rows['corpus/t/' + file_name]['member']
        ok = seen == member and rows['corpus/t/main.lu']['member'] is False
        print(('PASS' if ok else 'FAIL') + f' standalone-reader-{name}'
              + ('' if ok else f': the reader says member={seen}, the clause says member={member}'), flush=True)
        failures += not ok
    return failures


def reference(out):
    failures = 0
    for name, work, want, _ in entry_trees(out / 'reference'):
        native = run([ROOT / '.wolf-bin/wolf', 'run', '--no-cache', 'main.lu'], work)
        interp = run([ROOT / '.wolf-bin/lupin', 'conform-run', '--json', 'main.lu'], work)
        try:
            seen = json.loads(interp.stdout)
        except (ValueError, TypeError):
            seen = {}
        ok = native.returncode == 0 and native.stdout.decode(errors='replace') == want \
            and seen.get('verdict') == 'exit(0)' and (seen.get('stdout_inline') or '') == want
        print(('PASS' if ok else 'FAIL') + f' standalone-reference-{name}'
              + ('' if ok else f': wolf {native.returncode} {native.stdout[:80]!r} {native.stderr[:160]!r}; lupin {seen!r}'),
              flush=True)
        failures += not ok
    return failures


def first_error(stderr):
    import re
    m = re.search(rb':(\d+):(\d+): error\[([EF]\d{4})\]', stderr)
    return [m.group(3).decode(), int(m.group(1)), int(m.group(2))] if m else None


def check(compiler, engine, out):
    failures = 0
    rows = 0
    for name, work, want, expect in entry_trees(out):
        rows += 1
        fir = run([compiler, '--emit=fir', 'main.lu'], work)
        if expect != 'run':
            got = first_error(fir.stderr)
            ok = fir.returncode != 0 and got == expect
            print(('PASS' if ok else 'FAIL') + f' standalone-{name}-{engine} {expect[0]} at {expect[1]}:{expect[2]}'
                  + ('' if ok else f': exit {fir.returncode} {got} {fir.stderr[:200]!r}'), flush=True)
            failures += not ok
            continue
        if fir.returncode != 0:
            print(f'FAIL standalone-{name}-{engine} fenrir exit {fir.returncode}: {fir.stderr[:240]!r}', flush=True)
            failures += 1
            continue
        if engine == 'interpreter':
            (work / 'main.fir').write_bytes(fir.stdout)
            r = run([compiler, 'interpret', 'main.fir', '--steps', '1000000', '--bytes', str(16 << 20),
                     '--report', 'outcome.txt'], work)
            outcome = (work / 'outcome.txt').read_text() if (work / 'outcome.txt').is_file() else None
        else:
            built = run([compiler, 'build', 'main.lu', '-o', 'program'], work)
            if built.returncode != 0:
                print(f'FAIL standalone-{name}-{engine} build exit {built.returncode}: {built.stderr[:240]!r}', flush=True)
                failures += 1
                continue
            r = run([work / 'program'], work)
            outcome = f'exit {r.returncode}\n'
        ok = r.returncode == 0 and outcome == 'exit 0\n' and r.stdout.decode(errors='replace') == want
        print(('PASS' if ok else 'FAIL') + f' standalone-{name}-{engine}'
              + ('' if ok else f': exit {r.returncode} {outcome!r} {r.stdout[:120]!r}, wanted {want!r}'), flush=True)
        failures += not ok
    print(f'standalone: {rows} rows on the {engine}, {failures} failed', flush=True)
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('mode', choices=('check',))
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--engine', choices=('interpreter', 'native'), required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--reference', action='store_true')
    a = p.parse_args()
    out = a.out.resolve()
    failures = reader(out) if a.engine == 'interpreter' else 0
    if a.reference:
        failures += reference(out)
    failures += check(a.compiler.resolve(), a.engine, out)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
