#!/usr/bin/env python3
"""Exercise the GNU-as staging entry point with the pinned Clef fetch policy and no WAN."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ORACLE = ROOT / '.wolf-bin/clef-oracle'
LIVE = 'https://archive.ubuntu.com/ubuntu/'
SNAPSHOT = 'https://snapshot.ubuntu.com/ubuntu/20261024T120000Z/'
NAMES = ('binutils-x86-64-linux-gnu', 'libbinutils', 'libctf-nobfd0', 'libctf0', 'libsframe1')

# Log attempts, not just successful transfers. dpkg-deb checks what it was
# handed and creates only the filesystem shape of a successful extraction.
COMMAND = '''
import json, os, pathlib, sys
root = pathlib.Path(os.environ['GAS_FIXTURE'])
plan = json.loads((root / 'plan.json').read_text())
log = root / 'commands.jsonl'
args = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).name
if name == 'curl':
    url = next(arg for arg in args if arg.startswith('https://'))
    previous = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    ordinal = previous.count(['curl', url])
    with log.open('a') as f:
        f.write(json.dumps(['curl', url]) + '\\n')
    answers = plan['routes'].get(url, [404]) if plan['online'] else [0]
    answer = answers[min(ordinal, len(answers) - 1)]
    if '--write-out' in args:
        print('200' if answer == 'corrupt' else str(answer).zfill(3), end='')
    if answer not in (200, 'corrupt'):
        sys.exit(6 if answer == 0 else 22)
    out = pathlib.Path(args[args.index('-o') + 1])
    out.write_bytes(b'corrupt download' if answer == 'corrupt' else
                    b'locked fixture bytes: ' + url.rsplit('/', 1)[1].removesuffix('.deb').encode())
else:
    assert args[0] == '-x', args
    with log.open('a') as f:
        f.write(json.dumps(['extract', str(args[1])]) + '\\n')
    assert pathlib.Path(args[1]).read_bytes().startswith(b'locked fixture bytes: ')
    dest = pathlib.Path(args[2])
    (dest / 'usr/lib/x86_64-linux-gnu').mkdir(parents=True)
    (dest / 'usr/bin').mkdir(parents=True)
    (dest / 'usr/bin/x86_64-linux-gnu-as').write_bytes(b'fixture only; never executed')
'''


class FetchGas(unittest.TestCase):
    def setUp(self):
        (ROOT / 'target').mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='fetch-gas-unit-', dir=ROOT / 'target')
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.fetch = self.work / 'tests/backend/fetch-gas.py'
        self.fetch.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / 'tests/backend/fetch-gas.py', self.fetch)
        self.clef = self.work / '.wolf-bin/clef'
        self.oracle = self.work / '.wolf-bin/clef-oracle'
        self.policy = self.oracle / 'tools/in-container'
        self.policy.parent.mkdir(parents=True)
        shutil.copyfile(ORACLE / 'tools/in-container', self.policy)
        self.cache = self.work / '.wolf-bin/downloads'
        self.out = self.work / 'out'
        self.payloads = {name: ('locked fixture bytes: ' + name).encode() for name in NAMES}
        self.packages = [dict(name=name, version='2.42-4ubuntu2.10', filename=name + '.deb',
                              url=LIVE + 'pool/main/b/binutils/' + name + '.deb',
                              sha256=hashlib.sha256(self.payloads[name]).hexdigest()) for name in NAMES]
        self.transport = [dict(p, url=SNAPSHOT + p['url'].removeprefix(LIVE)) for p in self.packages]
        self.write_lock(self.clef, self.packages)
        self.write_lock(self.oracle, self.transport)
        self.routes = {p['url']: [200] for p in self.transport}
        self.routes.update({p['url']: [200] for p in self.packages})
        self.bin = self.work / 'bin'
        self.bin.mkdir()
        for name in ('curl', 'dpkg-deb'):
            command = self.bin / name
            command.write_text(f'#!{sys.executable} -I\n{COMMAND}')
            command.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}', HOME=str(self.work),
                        SHELL='/bin/sh', GAS_FIXTURE=str(self.work))
        self.env.pop('FENRIR_GAS_OFFLINE', None)

    @staticmethod
    def write_lock(root, packages):
        lock = root / 'ci/oracle-lock.json'
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(json.dumps({'packages': packages}))

    def commands(self, kind):
        log = self.work / 'commands.jsonl'
        if not log.exists():
            return []
        return [arg for line in log.read_text().splitlines() for command, arg in [json.loads(line)]
                if command == kind]

    def seed(self):
        self.cache.mkdir(parents=True)
        for p in self.packages:
            (self.cache / (p['sha256'] + '.deb')).write_bytes(self.payloads[p['name']])

    def invoke(self, *args, online=True, env=None):
        (self.work / 'plan.json').write_text(json.dumps(dict(online=online, routes=self.routes)))
        argv = [sys.executable, '-I', str(self.fetch), '--clef-source', str(self.clef)]
        if '--download-only' not in args:
            argv += ['--out', str(self.out)]
        return subprocess.run(argv + list(args), cwd=self.work, env={**self.env, **(env or {})},
                              capture_output=True, text=True, timeout=20)

    def denied(self, result, p, reason):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(f'FETCH-FAILURE gas-packages: {p["filename"]}: {reason}', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.commands('extract'), [])

    def assert_manifest(self):
        extracted = [self.out / name / 'extracted' for name in NAMES]
        expected = {'assembler': str(extracted[0] / 'usr/bin/x86_64-linux-gnu-as'),
                    'library_path': ':'.join(str(d / 'usr/lib/x86_64-linux-gnu') for d in extracted),
                    'packages': self.packages}
        self.assertEqual((self.out / 'gas.json').read_bytes(), (json.dumps(expected, indent=2) + '\n').encode())

    def test_warm_offline(self):
        self.seed()
        # The original CLI must succeed with transport denied, even without --offline.
        p = self.invoke(online=False)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.commands('curl'), [])
        self.assert_manifest()

    def test_warm_no_transport(self):
        p = self.invoke('--download-only')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.commands('extract'), [])
        self.assertCountEqual([f.name for f in self.cache.iterdir()], [p['sha256'] + '.deb' for p in self.packages])
        cold = self.commands('curl')
        self.assertEqual(cold, [p['url'] for p in self.transport])
        p = self.invoke(env={'FENRIR_GAS_OFFLINE': '1'})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('GAS-PACKAGES files=5 cache=5 snapshot=0 live=0', p.stdout)
        self.assertEqual(self.commands('curl'), cold)
        self.assert_manifest()

    def test_cold_offline(self):
        self.denied(self.invoke('--offline'), self.packages[0], 'missing from offline cache')
        self.assertEqual(self.commands('curl'), [])

    def test_corrupt_cache(self):
        self.seed()
        # Damage the final package so the row also proves nothing is extracted
        # before verification of the whole set succeeds.
        row = self.packages[-1]
        damaged = self.cache / (row['sha256'] + '.deb')
        damaged.write_bytes(b'corrupt cache')
        self.denied(self.invoke(online=False), row, 'digest mismatch from cache')
        self.assertEqual(self.commands('curl'), [])
        self.assertEqual(damaged.read_bytes(), b'corrupt cache')

    def test_retired_live_url(self):
        live, snapshot = self.packages[0]['url'], self.transport[0]['url']
        self.routes[snapshot] = [503, 200]
        self.routes[live] = [404]
        p = self.invoke()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.commands('curl'), [snapshot, live, snapshot] + [p['url'] for p in self.transport[1:]])
        self.assertIn('GAS-PACKAGES files=5 cache=0 snapshot=5 live=0', p.stdout)
        self.assert_manifest()

    def test_unavailable(self):
        live, snapshot = self.packages[0]['url'], self.transport[0]['url']
        self.routes[snapshot], self.routes[live] = [410], [404]
        self.denied(self.invoke(), self.packages[0], 'unavailable')
        self.assertEqual(self.commands('curl'), [snapshot, live])
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_corrupt_download(self):
        snapshot = self.transport[0]['url']
        self.routes[snapshot] = ['corrupt']
        self.denied(self.invoke(), self.packages[0], 'digest mismatch from snapshot')
        self.assertEqual(self.commands('curl'), [snapshot])
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_lock_drift(self):
        self.transport[-1]['sha256'] = '0' * 64
        self.write_lock(self.oracle, self.transport)
        self.denied(self.invoke(), self.packages[-1], 'transport lock differs (sha256)')
        self.assertEqual(self.commands('curl'), [])


class Rows(unittest.TextTestResult):
    def row(self, verdict, test):
        name = test._testMethodName.removeprefix('test_').replace('_', '-')
        print(f'{verdict} fetch-gas-{name}', flush=True)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.row('PASS', test)

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.row('FAIL', test)

    def addError(self, test, error):
        super().addError(test, error)
        self.row('FAIL', test)


if __name__ == '__main__':
    unittest.main(verbosity=0, testRunner=unittest.TextTestRunner(verbosity=0, resultclass=Rows))
