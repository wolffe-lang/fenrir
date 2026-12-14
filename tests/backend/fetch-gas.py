#!/usr/bin/env python3
"""Stage or extract the five GNU as debs locked by Clef."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
WANTED = {'binutils-x86-64-linux-gnu', 'libbinutils', 'libsframe1', 'libctf0', 'libctf-nobfd0'}


class GasFailure(Exception):
    pass


def selected(source):
    path = source / 'ci/oracle-lock.json'
    packages = [p for p in json.loads(path.read_text())['packages'] if p['name'] in WANTED]
    if len(packages) != len(WANTED) or {p['name'] for p in packages} != WANTED:
        raise GasFailure(f'{path}: expected one entry for each of the five GNU as packages')
    return packages


def stage(packages, source, cache, offline):
    # This is a verified, pinned source archive, not code from the package cache.
    policy = runpy.run_path(str(source / 'tools/in-container'))
    check, download = policy['digest'], policy['download']
    download.__globals__['RETRY_PAUSES'] = (policy['FETCH_SECONDS'],) * 2  # plant: no retry fits
    transport = {p['name']: p for p in selected(source)}
    for p in packages:
        row = transport[p['name']]
        for key in ('version', 'filename', 'sha256'):
            if row[key] != p[key]:
                raise GasFailure(f'{p["filename"]}: transport lock differs ({key})')
        if not re.fullmatch(r'[0-9a-f]{64}', p['sha256']):
            raise GasFailure(f'{p["filename"]}: invalid SHA-256 pin')

    if not offline:
        cache.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + policy['FETCH_SECONDS']
    counts = {'cache': 0, 'snapshot': 0, 'live': 0}
    archives = []
    for p in packages:
        name = p['filename']
        archive = cache / (p['sha256'] + '.deb')
        if archive.is_symlink() or (archive.exists() and not archive.is_file()):
            raise GasFailure(f'{name}: cache entry is not a regular file')
        if archive.exists():
            if check(archive) != p['sha256']:
                raise GasFailure(f'{name}: digest mismatch from cache')
            origin = 'cache'
        else:
            if offline:
                raise GasFailure(f'{name}: missing from offline cache (stage with --download-only)')
            try:
                origin = download(transport[p['name']], archive, deadline)
            except policy['FetchFailure'] as exc:
                raise GasFailure(str(exc)) from None
        counts[origin] += 1
        archives.append(archive)
        print(f'PINNED GNU-AS PACKAGE {p["name"]} {p["sha256"]} source={origin}', flush=True)
    print(f'GAS-PACKAGES files={len(archives)} ' + ' '.join(f'{k}={n}' for k, n in counts.items()), flush=True)
    return archives


def extract(packages, archives, out):
    out.mkdir(parents=True, exist_ok=False)
    libraries = []
    assembler = None
    for p, archive in zip(packages, archives, strict=True):
        extracted = out / p['name'] / 'extracted'
        extracted.mkdir(parents=True)
        subprocess.run(['dpkg-deb', '-x', str(archive), str(extracted)], check=True)
        libraries.append(str((extracted / 'usr/lib/x86_64-linux-gnu').resolve()))
        if p['name'] == 'binutils-x86-64-linux-gnu':
            assembler = (extracted / 'usr/bin/x86_64-linux-gnu-as').resolve()
    if assembler is None or not assembler.is_file():
        raise GasFailure('locked GNU assembler missing after extraction')
    # Keep the original assembly pin's package rows byte-for-byte in the
    # manifest. The newer transport pin changes where, not what, we fetch.
    config = {'assembler': str(assembler), 'library_path': ':'.join(libraries), 'packages': packages}
    (out / 'gas.json').write_text(json.dumps(config, indent=2) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--clef-source', type=Path, default=ROOT / '.wolf-bin/clef', help='assembler source pin')
    ap.add_argument('--clef-oracle', type=Path, default=ROOT / '.wolf-bin/clef-oracle', help='oracle transport pin')
    ap.add_argument('--cache', type=Path, default=ROOT / '.wolf-bin/downloads')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path, help='extract to a fresh directory and write gas.json')
    mode.add_argument('--download-only', action='store_true', help='stage verified debs without extracting')
    ap.add_argument('--offline', action='store_true', default=os.environ.get('FENRIR_GAS_OFFLINE') == '1',
                    help='use cached debs only (also FENRIR_GAS_OFFLINE=1)')
    a = ap.parse_args()
    try:
        packages = selected(a.clef_source)
        archives = stage(packages, a.clef_oracle, a.cache, a.offline)
        if a.out is not None:
            extract(packages, archives, a.out)
    except (GasFailure, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f'FETCH-FAILURE gas-packages: {exc}', file=sys.stderr, flush=True)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
