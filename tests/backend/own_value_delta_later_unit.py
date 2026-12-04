#!/usr/bin/env python3
"""A later exact delta supersedes an overlapping earlier row without editing either seal."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import own_value_delta as delta

BASE = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 3\ncall 4 0 1 1 0\ncall 4 0 1 1 0\nreturn 0 0 0 0\nend\n'
LATEST = b'fir 1\nfunctions 1\nfunction 0 0 0 1\nblock 0 1\nreturn 0 0 0 0\nend\n'


class LaterDelta(unittest.TestCase):
    def test_later_stage_supersedes_earlier_exact_record(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as temp:
            root = Path(temp)
            source = root / '.wolf-bin/reference/corpus/a.lu'
            source.parent.mkdir(parents=True)
            source.write_bytes(b'source')
            row = dict(file='corpus/a.lu', source_sha256=delta.digest(b'source'),
                       asm_sha256=delta.digest(b'old assembly'), fir_sha256=delta.digest(BASE))
            baseline = root / 'baseline.json'
            changes = root / 'earlier-changes.json'
            later = root / 'later-changes.json'
            baseline.write_text(json.dumps(dict(rows=[row])))
            earlier = dict(file=row['file'], why='the earlier stage removes one of two calls',
                           fir_sha256=delta.digest(BASE), opcodes=delta.opcodes(BASE), change={'call': -1})
            changes.write_text(json.dumps(dict(rows=[earlier])))
            later.write_text(json.dumps(dict(rows=[dict(file=row['file'], why='the later stage removes the remaining call')])))
            saved = [p.read_bytes() for p in (baseline, changes, later)]
            def emit(compiler, mode, source):
                return b'new assembly' if mode == 'asm' else LATEST
            with patch.object(delta, 'ROOT', root), patch.object(delta, 'emit', emit), redirect_stdout(io.StringIO()):
                result = delta.check(Path('compiler'), baseline, changes, also=[later])
            if result != 0:
                print('FAIL own-value-later-supersedes the earlier opcode record still overrules its later exact check', flush=True)
            self.assertEqual(result, 0)
            self.assertEqual(saved, [p.read_bytes() for p in (baseline, changes, later)])

    def test_latest_record_still_requires_its_exact_change(self):
        source = b'source'
        row = dict(file='corpus/a.lu', source_sha256=delta.digest(source),
                   asm_sha256=delta.digest(b'old'), fir_sha256=delta.digest(BASE))
        record = dict(fir_sha256=delta.digest(BASE), opcodes=delta.opcodes(BASE), change={'call': -2})
        problems, _ = delta.judge(row, {row['file']: record}, b'new', b'new', BASE, source)
        self.assertTrue(problems, 'allowing an earlier seal to defer must not relax the latest exact check')
        problems, moved = delta.judge(row, {row['file']: record}, b'new', b'new', LATEST, source)
        self.assertFalse(problems)
        self.assertTrue(moved)


if __name__ == '__main__':
    unittest.main()
