#!/usr/bin/env -S python3 -I
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def source_header_work_tag(text):
    """Identify a numbered work tag at the start of the first source comment.

    A header is public documentation, not private work provenance. Ordinary
    filenames and later comments are outside this deliberately small guard.
    """
    import re
    first = re.search(r'(?m)^[ \t]*(/\*|//|#(?!\!))', text)
    if first is None:
        return False
    tail = text[first.end():]
    if first[1] == '/*':
        tail = tail.split('*/', 1)[0]
        title = next((line.strip().lstrip('*').strip() for line in tail.splitlines()
                      if line.strip().lstrip('*').strip()), '')
    else:
        title = tail.split('\n', 1)[0].strip()
    return re.match(r'fn[0-9]{2,}[a-z]?\b', title, re.I) is not None


class PublicSourceHeaders(unittest.TestCase):
    """Before header cleanup the tracked-source row must fail, then pass.

    Restoring just the old measurement-helper header must make it fail again.
    No source semantics, corpus membership or toolchain pin changes are needed.
    """
    def test_guard_rejects_work_tag_headers(self):
        tag = 'fn' + str(999)
        for text in (f'/* {tag}, helper */\nint main(void) {{}}',
                     f'/*\n * {tag}: helper\n */', f'// {tag}: helper\n',
                     f'#!/bin/sh\n# {tag}: helper\n', f'# {tag.upper()}: helper\n'):
            with self.subTest(style=text[:2]):
                self.assertTrue(source_header_work_tag(text))

    def test_guard_keeps_public_headers_and_later_comments(self):
        tag = 'fn' + str(999)
        for text in ('int main(void) {}', '#!/bin/sh\nprintf ok\n',
                     '/* Measurement helper. */\n', '# helper.py: public description\n',
                     f'// Public description.\n// {tag}: later comment\n',
                     f'# {tag}_delta.py: public filename\n'):
            self.assertFalse(source_header_work_tag(text))

    def test_tracked_source_headers_are_public(self):
        names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
        suffixes = {'.lu', '.c', '.h', '.py', '.sh', '.s', '.yml', '.yaml', '.toml'}
        bad = []
        for name in filter(None, names):
            path = ROOT / name
            if path.is_symlink() or (path.suffix not in suffixes and path.suffix != ''):
                continue
            text = path.read_text()
            if path.suffix == '' and not text.startswith('#!'):
                continue
            if source_header_work_tag(text):
                bad.append(name)
        self.assertEqual(bad, [], 'source headers must describe their purpose, not a work identifier')


class Gates(unittest.TestCase):
    def invoke(self, tool, *args):
        return subprocess.run([str(ROOT / 'tools' / tool), *map(str, args)], capture_output=True, text=True)

    def test_string_gates_are_wired_on_both_machines(self):
        targets = {
            'ci/check': ['step string-fir ', 'step string-views ', 'step string-formats ',
                         'for rows in string_rows format_rows string_range_rows ruled_rows or_rows row_context_rows;',
                         'step string-corpus-lower ', 'step value-rendering ', 'step text-iteration ',
                         'step source-traps ', 'step binding-alternatives ', 'step map-tier-unit ', 'step map-refusals '],
            'tests/backend/run-linux': ['step native-source-twins ', 'step string-native ', 'step string-formats-native ',
                                        'step string-prediction-native ', 'step string-prediction-interpreter ',
                                        'step value-rendering-native ', 'step text-iteration-native ',
                                        'step source-traps-native ', 'step binding-alternatives-native ', 'step map-tier-unit ', 'step map-refusals '],
        }
        for path, entries in targets.items():
            text = (ROOT / path).read_text()
            for entry in entries:
                with self.subTest(path=path, entry=entry):
                    self.assertIn(entry, text)

    def test_linux_readiness_precedes_every_expensive_native_batch(self):
        text=(ROOT/'tests/backend/run-linux').read_text()
        self.assertIn('all|preflight|proof|proof-1|proof-2|lower|tranches|self-native)',text)
        self.assertLess(text.index('step linux-readiness '),text.index('step enum-native '))
        self.assertLess(text.index('step linux-readiness '),text.index('step lower-linux '))
        self.assertLess(text.index('step lower-native-smoke '),text.index('step enum-native '))
        self.assertIn('step linux-readiness-unit ',(ROOT/'ci/check').read_text())

    def test_every_linux_part_first_runs_the_region_scaling_path_small(self):
        # The proof's region-scaling step runs near its end; the same path, small (--smoke), runs in every part's
        # preflight, so a broken measurement refuses in the first minute.
        text=(ROOT/'tests/backend/run-linux').read_text()
        flight=text.split('preflight_steps="',1)[1].split('"',1)[0].split()
        self.assertIn('region-scaling-smoke',flight)
        smoke=text.index('step region-scaling-smoke python3 -I tests/memory/region_scaling.py target/fenrir --out target/region-scaling-smoke --smoke\n')
        self.assertLess(text.index('step lower-native-smoke '),smoke)
        self.assertLess(smoke,text.index('if [[ $part == preflight ]]; then exit 0; fi'))
        self.assertLess(smoke,text.index('step region-scaling '))

    def test_parenthesized_or_question_is_preserved_without_parity_credit(self):
        question=json.loads((ROOT/'tests/types/parenthesized-or-open.json').read_text())
        self.assertEqual((question['status'],question['reference_issue'],question['parity_credit']),
                         ('parked','wolf-lang#1109',0))
        self.assertIn('W((A(x) | B(x)))',question['source'])
        for tier in ('native','checked'):
            self.assertEqual([d['code'] for d in question['answers'][tier]['record']['diagnostics']],
                             ['E0801','E0808'])
        self.assertEqual(question['answers']['lupin']['record']['verdict'],'unsupported')
        self.assertEqual(question['answers']['fenrir'],dict(tool_exit=2,code='E0401',site=[3,37],span=[90,103]))
        self.assertIn("'parenthesized-nested-open-1109'",(ROOT/'tests/types/or_rows.py').read_text())

    def test_every_native_assembly_fixture_has_a_source_twin(self):
        import importlib.util
        path=ROOT/'tests/backend/linux.py'
        spec=importlib.util.spec_from_file_location('native_source_twins',path)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        cases=list(tool.rows.fixtures())
        self.assertEqual(len(cases),len({name for name,_,_ in cases}))
        for name,_,expected in cases:
            with self.subTest(name=name):
                source=tool.wolf_source(name)
                self.assertIn('fn main()',source)
                if name=='blob-boundaries':
                    literal=source.split('print("',1)[1].split('")',1)[0]
                    self.assertEqual(literal.replace('\\0','\0')+'\n',expected)

    def test_string_prediction_reports_missing_harness_table(self):
        import contextlib
        import importlib.util
        import io
        from unittest.mock import patch
        path = ROOT / 'tests/strings/corpus.py'
        spec = importlib.util.spec_from_file_location('string_corpus', path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            output = io.StringIO()
            argv = ['corpus', '--compiler', str(ROOT / 'target/fenrir'), '--mode', 'native', '--out', temp]
            with patch.object(tool.sys, 'argv', argv), patch.object(tool.sys, 'platform', 'linux'), \
                 patch.object(tool.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)) as run, \
                 contextlib.redirect_stdout(output):
                self.assertEqual(tool.main(), 1)
            self.assertIn('FAIL string-differential harness wrote no table, status 7', output.getvalue())
            self.assertEqual(run.call_args.kwargs['env']['FENRIR_ORACLE_SANDBOX'], '1')

    def test_render_reference_refusal_is_named_and_never_parity(self):
        import hashlib
        import importlib.util
        path = ROOT / 'tests/strings/format.py'
        spec = importlib.util.spec_from_file_location('render_reference_runner', path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        refusal = {'verdict': 'unsupported', 'x-unsupported-construct': 'unit-typed enum payloads'}
        self.assertFalse(tool.reference_matches(refusal, 'E.V(())\n'))
        self.assertTrue(tool.reference_matches(refusal, 'E.V(())\n', 'unit-typed enum payloads'))
        self.assertFalse(tool.reference_matches(refusal, 'E.V(())\n', 'another construct'))
        accepted = {'verdict': 'exit(0)', 'stdout_sha256': hashlib.sha256(b'E.V(())\n').hexdigest()}
        self.assertTrue(tool.reference_matches(accepted, 'E.V(())\n'))
        self.assertFalse(tool.reference_matches(accepted, 'E.V(())\n', 'unit-typed enum payloads'))
        empty = {'verdict': 'exit(0)', 'stdout_inline': None, 'stdout_sha256': None}
        self.assertTrue(tool.reference_matches(empty, ''))
        self.assertFalse(tool.reference_matches(empty, 'not empty'))

    def test_subset_rejects_added_construct(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            source = Path(temp) / 'src'
            source.mkdir()
            (source / 'main.lu').write_text('trait Planted {}\n')
            result = self.invoke('check-subset', '--source', source)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('subset', result.stdout)

    def test_diagnostics_both_directions(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            source = Path(temp) / 'src'
            source.mkdir()
            catalog = Path(temp) / 'catalog.md'
            catalog.write_text('# Empty\n')
            (source / 'bad.lu').write_text('fn f() { eprint("E9999: planted") }\n')
            result = self.invoke('check-diagnostics', '--source', source, '--catalog', catalog)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('E9999', result.stdout)
            (source / 'bad.lu').write_text('// E9999: only a comment\n')
            catalog.write_text('| `E9999` | planted unused code |\n')
            result = self.invoke('check-diagnostics', '--source', source, '--catalog', catalog)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('E9999', result.stdout)

    def test_determinism_red_and_green(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            a, b = Path(temp) / 'a', Path(temp) / 'b'
            a.write_bytes(b'one')
            b.write_bytes(b'one')
            self.assertEqual(self.invoke('check-determinism', '--compare', a, b).returncode, 0)
            b.write_bytes(b'two')
            result = self.invoke('check-determinism', '--compare', a, b)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('determinism', result.stdout)

    def test_skip_loud_and_strict(self):
        loose = self.invoke('check-skips', '--skip', 'planted environment gap')
        self.assertEqual(loose.returncode, 0)
        self.assertIn('SKIP planted environment gap', loose.stdout)
        strict = self.invoke('check-skips', '--strict', '--skip', 'planted environment gap')
        self.assertNotEqual(strict.returncode, 0)
        self.assertIn('SKIP planted environment gap', strict.stdout)

    def test_subset_stale_counts_unproved_claim_and_closed_gap(self):
        import re
        original = (ROOT / 'docs/SUBSET.md').read_text()
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            catalog = Path(temp) / 'subset.md'
            variants = [
                ('stale used count', re.sub(r'(\| `identifier` \| )\d+', r'\g<1>999999', original)),
                ('compiled claim lacks passing row', original.replace('| no |', '| F1:tests/subset/missing.py |', 1)),
                ('compiled subset gap', original.replace('close_gap: false', 'close_gap: true')),
            ]
            for expected, text in variants:
                catalog.write_text(text)
                result = self.invoke('check-subset', '--subset', catalog)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stdout)

    def test_named_fir_diagnostic_requires_catalog_entry(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            source = Path(temp) / 'src'
            source.mkdir()
            catalog = Path(temp) / 'catalog.md'
            catalog.write_text('# Empty\n')
            (source / 'bad.lu').write_text('fn f() { eprint("FIR_TYPE: planted") }\n')
            result = self.invoke('check-diagnostics', '--source', source, '--catalog', catalog)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('FIR_TYPE', result.stdout)
            catalog.write_text('| `FIR_TYPE` | mismatched FIR type |\n')
            self.assertEqual(self.invoke('check-diagnostics', '--source', source, '--catalog', catalog).returncode, 0)

    def test_refusal_is_not_agreement(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            table = Path(temp) / 'observations.json'
            table.write_text(json.dumps({'rows': [{'file': 'hello.lu', 'expected': 'run(exit=0)',
                'wolf': {'verdict': 'exit(0)', 'stdout': ''},
                'lupin': {'verdict': 'exit(0)', 'stdout': ''},
                'fenrir': {'verdict': 'refused', 'stdout': '', 'exit': 2}}]}))
            result = self.invoke('differ', 'compare', '--input', table)
            self.assertNotEqual(result.returncode, 0)
            data = json.loads(result.stdout)
            self.assertEqual(data['rows'][0]['verdict'], 'fenrir-refuses')
            self.assertEqual(data['coverage']['same'], 0)

    def test_selection_narrows_and_names_known_rows(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
            table = Path(temp) / 'observations.json'
            same = {'verdict': 'exit(0)', 'stdout': ''}
            table.write_text(json.dumps({'identity': {}, 'rows': [
                {'file': 'corpus/a.lu', 'expected': 'run(exit=0)', 'wolf': same, 'lupin': same, 'fenrir': same},
                {'file': 'corpus/b.lu', 'expected': 'run(exit=0)', 'wolf': same, 'lupin': same,
                 'fenrir': {'verdict': 'refused', 'stdout': '', 'exit': 4, 'build_exit': 4}}]}))
            chosen = Path(temp) / 'core.json'
            chosen.write_text(json.dumps({'core': ['corpus/a.lu']}))
            compact = Path(temp) / 'verdicts.json'
            result = self.invoke('differ', 'compare', '--input', table, '--select', chosen, '--table', compact)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(compact.read_text())
            self.assertEqual([r['file'] for r in data['rows']], ['corpus/a.lu'])
            self.assertEqual(data['counts']['same'], 1)
            whole = self.invoke('differ', 'compare', '--input', table)
            self.assertNotEqual(whole.returncode, 0)
            self.assertEqual(json.loads(whole.stdout)['counts']['fenrir-refuses'], 1)
            chosen.write_text(json.dumps({'rows': [{'file': 'corpus/a.lu', 'cls': 'core'}, {'file': 'corpus/b.lu', 'cls': 'out-of-core'}]}))
            census = self.invoke('differ', 'compare', '--input', table, '--select', chosen)
            self.assertEqual(census.returncode, 0, census.stderr)
            self.assertEqual([r['file'] for r in json.loads(census.stdout)['rows']], ['corpus/a.lu'])
            chosen.write_text(json.dumps(['corpus/missing.lu']))
            self.assertNotEqual(self.invoke('differ', 'compare', '--input', table, '--select', chosen).returncode, 0)


class ChildPaths(unittest.TestCase):
    """A child run with a working directory of its own must not be handed a path relative to the
    caller's: a relative --out once made every native mode case fail to read its own source."""
    def spawners(self):
        found = set()
        for path in sorted((ROOT / 'tests').rglob('*.py')) + sorted((ROOT / 'tools').glob('*')):
            if path.is_file() and path.name != 'frame.py' and 'cwd=' in path.read_text(errors='replace'):
                found.add(str(path.relative_to(ROOT)))
        return found

    def test_every_harness_that_sets_a_working_directory_is_listed(self):
        listed = json.loads((ROOT / 'tests/spawn-cwd.json').read_text())['harnesses']
        found = self.spawners()
        self.assertEqual(sorted(found - set(listed)), [], 'a harness sets cwd= without a spawn-cwd.json entry')
        self.assertEqual(sorted(set(listed) - found), [], 'a spawn-cwd.json entry no longer sets cwd=')
        import re
        gates = {name: (ROOT / name).read_text() for name in ('ci/check', 'tests/backend/run-linux')}
        for path, entry in listed.items():
            with self.subTest(path=path):
                if entry.get('callers'):
                    calls = [line for text in gates.values() for line in text.splitlines()
                             if path in line and '--out' in line]
                    self.assertTrue(calls, f'{path} is held by its callers, but no gate call names --out')
                    for line in calls:
                        out = re.search(r'--out (\S+)', line)[1]
                        self.assertTrue(out.startswith(('"$root/', '$root/')), f'{path}: {line.strip()}')
                    continue
                self.assertTrue(entry['evidence'] in (ROOT / path).read_text(),
                                f"{path} {entry['how']}, but its line {entry['evidence']!r} is missing")


class GateOrder(unittest.TestCase):
    def test_the_subset_claims_run_after_the_build(self):
        text = (ROOT / 'ci/check').read_text()
        self.assertLess(text.index('step build tools/build'), text.index('step subset tools/check-subset'))

    def test_the_proof_fetches_before_it_builds(self):
        # Check the order here; fetch_gas_unit.py exercises the real bounded retry path.
        text = (ROOT / 'tests/backend/run-linux').read_text()
        steps = ('step fetch tools/fetch-toolchain', 'step fetch-gas-unit ',
                 'step fetch-gas ', 'step build tools/build')
        offsets = [text.index(step) for step in steps]
        self.assertEqual(offsets, sorted(offsets))

    def test_a_record_sees_every_red_ci_step(self):
        # A record sets FENRIR_CI_KEEP_GOING so one take names every red step, not only the first;
        # ci/check still exits 1 when any step failed, and without it stops at the first red.
        text = (ROOT / 'ci/check').read_text()
        self.assertIn('if [[ -n ${FENRIR_CI_KEEP_GOING:-} ]]; then failed+=("$name"); else exit "$status"; fi', text)
        self.assertIn('if [[ ${#failed[@]} -gt 0 ]]; then echo "FAILED STEPS: ${failed[*]}"; exit 1; fi', text)

    def test_the_subset_counts_run_before_the_build(self):
        # The count of each construct in the source against the table needs no compiler, so a source
        # change without its table fails before any build, with the other build-free steps.
        text = (ROOT / 'ci/check').read_text()
        self.assertLess(text.index('step subset-counts tools/check-subset --counts'), text.index('step build tools/build'))


    def test_run_linux_keeps_fail_lines_at_column_0(self):
        # A record reads a step's FAIL lines at column 0, so a plant's fact line survives the gate's own display.
        text = (ROOT / 'tests/backend/run-linux').read_text()
        self.assertIn("sed '/^FAIL /!s/^/  /'", text)


class StagingSummary(unittest.TestCase):
    def test_runtime_banner_uses_the_selected_release(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('fetch_toolchain', str(ROOT / 'tools/fetch-toolchain'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        tool = importlib.util.module_from_spec(spec)
        loader.exec_module(tool)
        for version in ('0.2.39', '9.8.7'):
            text = tool.staging_summary([{'kind': 'runtime', 'version': version}])
            self.assertIn(version + ' musl release', text)
            self.assertNotIn('0.2.36', text)


class LinkBudgets(unittest.TestCase):
    def test_every_link_path_uses_two_gib(self):
        import re
        for path, name in (('tests/backend/linux.py', 'LINK_ADDRESS_SPACE'),
                           ('tests/lower/check.py', 'LINK_ADDRESS_SPACE'),
                           ('tests/strings/format.py', 'LINK_ADDRESS_SPACE'),
                           ('tests/strings/traps.py', 'LINK_ADDRESS_SPACE'),
                           ('tests/numeric/fir.py', 'LINK_ADDRESS_SPACE'),
                           ('tools/differlib.py', 'BUILD_ADDRESS_SPACE')):
            with self.subTest(path=path):
                found = re.search(r'^' + name + r' = (\d+) << (\d+)$',
                                  (ROOT / path).read_text(), re.M)
                self.assertIsNotNone(found, path)
                self.assertEqual(int(found[1]) << int(found[2]), 2 << 30)


def runtime_entries_named_by_source():
    import re
    named = set()
    for path in (ROOT / 'src').rglob('*.lu'):
        named |= set(re.findall(r'__wolf_rt_[a-z0-9_]+', path.read_text()))
    return named


def abi_entry_table():
    """The `__wolf_rt_` names in docs/ABI.md's entry table (the first text block of its runtime C boundary)."""
    import re
    text = (ROOT / 'docs/ABI.md').read_text()
    section = text.split('## Runtime C boundary', 1)[1]
    block = re.search(r'```text\n(.*?)```', section, re.S)
    return set(re.findall(r'^(__wolf_rt_[a-z0-9_]+)\(', block[1], re.M))


def archive_symbols(archive):
    """The names a GNU ar archive's symbol index lists: the members' defined global symbols."""
    data = Path(archive).read_bytes()
    if not data.startswith(b'!<arch>\n'):
        raise ValueError('not an ar archive: ' + str(archive))
    name, size = data[8:24].rstrip(), int(data[56:66])
    width = {b'/': 4, b'/SYM64/': 8}.get(name)
    if width is None:
        raise ValueError('no symbol index first in ' + str(archive))
    body = data[68:68 + size]
    count = int.from_bytes(body[:width], 'big')
    names = body[width + count * width:].split(b'\0')[:count]
    return {n.decode() for n in names}


class RuntimeBoundary(unittest.TestCase):
    def test_every_runtime_entry_the_source_names_is_in_the_abi_entry_table(self):
        # docs/ABI.md's entry table is the list a pin bump reads (a renamed entry, such as list32's); a name
        # mentioned only in its prose or its change record does not count.
        named = runtime_entries_named_by_source()
        self.assertGreater(len(named), 40)
        self.assertEqual(sorted(named - abi_entry_table()), [])

    def test_every_runtime_entry_the_source_names_is_defined_by_the_pinned_runtime(self):
        # The staged musl archive (tools/fetch-toolchain, digest-checked against wolf-toolchain.toml) must define
        # every entry fenrir can emit a call to: a renamed or removed entry fails here on every host, before a link.
        archive = ROOT / '.wolf-bin/musl/libwolf_rt.a'
        self.assertTrue(archive.is_file(), 'stage the pinned toolchain first (tools/fetch-toolchain); not a skip')
        missing = sorted(runtime_entries_named_by_source() - archive_symbols(archive))
        self.assertEqual(missing, [])

    def test_archive_symbols_reads_a_gnu_symbol_index(self):
        def member(name, body):
            return name.ljust(16).encode() + b'0'.ljust(12) + b'0'.ljust(6) + b'0'.ljust(6) + b'644'.ljust(8) \
                + str(len(body)).ljust(10).encode() + b'`\n' + body + (b'\n' if len(body) % 2 else b'')
        index = (2).to_bytes(4, 'big') + (0).to_bytes(4, 'big') * 2 + b'__wolf_rt_a\0__wolf_rt_b\0'
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'lib.a'
            path.write_bytes(b'!<arch>\n' + member('/', index) + member('x.o/', b'\0' * 4))
            self.assertEqual(archive_symbols(path), {'__wolf_rt_a', '__wolf_rt_b'})
            path.write_bytes(b'!<arch>\n' + member('x.o/', b'\0' * 4))
            with self.assertRaises(ValueError):
                archive_symbols(path)


GATE_SCRIPTS = ('ci/check', 'ci/backend-core', 'tests/backend/run-linux')


def gate_steps(path):
    """The step names a gate script runs (`step NAME ...` on a line that is not a comment)."""
    import re
    lines = [line for line in (ROOT / path).read_text().splitlines() if not line.lstrip().startswith('#')]
    return set(re.findall(r'\bstep\s+"?([A-Za-z0-9_$.-]+)', '\n'.join(lines)))


class RetiredChecks(unittest.TestCase):
    def test_retired_checks_stay_retired_and_their_replacements_stay_live(self):
        # tests/retired-checks.json: a retired check names what it protected and the live checks holding it now.
        data = json.loads((ROOT / 'tests/retired-checks.json').read_text())
        steps = {gate: gate_steps(gate) for gate in GATE_SCRIPTS}
        texts = {gate: (ROOT / gate).read_text() for gate in GATE_SCRIPTS}
        self.assertTrue(data['retired'])
        for check in data['retired']:
            with self.subTest(retired=check['name']):
                self.assertTrue(check['why'].strip() and check['protected'].strip() and check['held_by'])
                self.assertTrue((ROOT / check['record']).is_file(), 'a retired check keeps its record')
                script = check['command'].split()[2]
                mode = ' '.join(check['command'].split()[3:])
                for gate in GATE_SCRIPTS:
                    self.assertNotIn(check['name'], steps[gate], f'{check["name"]} is back in {gate}')
                    self.assertNotIn(f'{script} {mode}'.strip(), texts[gate], f'{check["name"]} runs again in {gate}')
                for replacement in check['held_by']:
                    self.assertIn(replacement['step'], steps[replacement['gate']],
                                  f'{replacement["step"]} no longer runs in {replacement["gate"]}')


class InterpreterBudget(unittest.TestCase):
    def test_the_differ_default_budget_is_ten_million_and_documented(self):
        # Three region members need 1.25M to 4.63M steps (docs/HARNESS.md); a budget refusal stays named by the
        # suites that pass their own budget (tests/backend/interpreter.py).
        import re
        found = re.search(r"'--interpreter-steps', type=int, default=(\d+)\)", (ROOT / 'tools/differ').read_text())
        self.assertIsNotNone(found)
        self.assertEqual(int(found[1]), 10_000_000)
        self.assertRegex((ROOT / 'docs/HARNESS.md').read_text(), r'default to\s+10,000,000 instructions')


class SourcePins(unittest.TestCase):
    def setUp(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('pin_toolchain', str(ROOT / 'tools/pin-toolchain'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        self.tool = importlib.util.module_from_spec(spec)
        loader.exec_module(self.tool)

    def test_repin_changes_only_selected_source(self):
        import tomllib
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        revision = '6cec81a' + '0' * 33
        with patch.object(self.tool, 'stable', return_value={'sha': revision}) as api, \
             patch.object(self.tool, 'download', return_value=Path('sealed.tar.gz')) as download, \
             patch.object(self.tool, 'twice', return_value='1' * 64) as digest:
            changed = self.tool.repin_source(original, 'ligature', '6cec81a')
        api.assert_called_once_with('repos/wolffe-lang/ligature/commits/6cec81a')
        url = f'https://codeload.github.com/wolffe-lang/ligature/tar.gz/{revision}'
        download.assert_called_once_with(url, self.tool.STAGE / 'downloads' / f'ligature-{revision}.tar.gz')
        digest.assert_called_once_with(Path('sealed.tar.gz'))
        before, after = tomllib.loads(original), tomllib.loads(changed)
        for old, new in zip(before['artifact'], after['artifact'], strict=True):
            if old['name'] == 'ligature':
                self.assertEqual(new, dict(old, rev=revision, url=url, sha256='1' * 64))
            else:
                self.assertEqual(old, new)

    def test_repin_clef_oracle_preserves_the_assembler_and_other_pins(self):
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        entries = self.tool.tomllib.loads(original)['artifact']
        revision = 'd7e1891' + '0' * 33
        before = [p for p in entries if p['name'] != 'clef-oracle']
        existing = dict(name='clef-oracle', kind='source', rev='0' * 40, url='old', sha256='0' * 64)
        for pins in (before, before + [existing]):
            with self.subTest(count=len(pins)):
                with patch.object(self.tool, 'stable', return_value={'sha': revision}) as api, \
                     patch.object(self.tool, 'download', return_value=Path('sealed.tar.gz')) as download, \
                     patch.object(self.tool, 'twice', return_value='1' * 64) as digest:
                    changed = self.tool.repin_source(self.tool.render(pins), 'clef-oracle', 'd7e1891')
                api.assert_called_once_with('repos/wolffe-lang/clef/commits/d7e1891')
                url = f'https://codeload.github.com/wolffe-lang/clef/tar.gz/{revision}'
                download.assert_called_once_with(url, self.tool.STAGE / 'downloads' / f'clef-oracle-{revision}.tar.gz')
                digest.assert_called_once_with(Path('sealed.tar.gz'))
                after = self.tool.tomllib.loads(changed)['artifact']
                self.assertEqual([p for p in after if p['name'] != 'clef-oracle'], before)
                self.assertEqual([p for p in after if p['name'] == 'clef-oracle'], [
                    dict(name='clef-oracle', kind='source', rev=revision, url=url, sha256='1' * 64)])

    def test_repin_refuses_non_backend_sources(self):
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        with patch.object(self.tool, 'stable') as api:
            for name in ('reference', 'runtime', 'unknown'):
                with self.assertRaises(ValueError):
                    self.tool.repin_source(original, name, '6cec81a')
        api.assert_not_called()

    def test_repin_refuses_unresolved_revision(self):
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        with patch.object(self.tool, 'stable', return_value={'sha': 'trunk'}), \
             patch.object(self.tool, 'download') as download:
            with self.assertRaises(ValueError):
                self.tool.repin_source(original, 'ligature', '6cec81a')
        download.assert_not_called()

    def test_reference_update_preserves_backend_pins(self):
        import tomllib
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        revision, tag = 'a' * 40, 'b' * 40
        requests = []

        def api(path):
            requests.append(path)
            if path.endswith('/git/ref/tags/v0.2.39'):
                return {'object': {'type': 'tag', 'sha': tag}}
            if path.endswith('/git/tags/' + tag):
                return {'object': {'type': 'commit', 'sha': revision}}
            repo, version = ('wolf', '0.2.39') if '/wolf-lang/' in path else ('lupin', '0.1.61')
            names = [f'{repo}-{version}-{p}.tar.gz' for p in self.tool.PLATFORMS]
            if repo == 'wolf':
                names.append(f'wolf-rt-{version}-x86_64-unknown-linux-musl.tar.gz')
            return {'assets': [{'name': name, 'browser_download_url': 'https://example.invalid/' + name,
                                'digest': 'sha256:' + '1' * 64} for name in names]}

        with patch.object(self.tool, 'stable', side_effect=api), \
             patch.object(self.tool, 'download', return_value=Path('sealed.tar.gz')), \
             patch.object(self.tool, 'twice', return_value='1' * 64) as digest, \
             patch.object(self.tool, 'runtime_digest', return_value='2' * 64) as runtime:
            changed = self.tool.repin_reference(original, '0.2.39', '0.1.61')
        before, after = tomllib.loads(original), tomllib.loads(changed)
        self.assertEqual(len(before['artifact']), len(after['artifact']))
        for old, new in zip(before['artifact'], after['artifact'], strict=True):
            name = old['name']
            if name in ('clef', 'clef-oracle', 'ligature', 'bundle'):
                self.assertEqual(old, new)
            elif name == 'reference':
                self.assertEqual(new['rev'], revision)
                self.assertEqual(new['url'], 'https://codeload.github.com/wolffe-lang/wolf-lang/tar.gz/' + revision)
            else:
                self.assertEqual(new['version'], '0.1.61' if name.startswith('lupin-') else '0.2.39')
                self.assertEqual(new['sha256'], '1' * 64)
        self.assertEqual(next(p for p in after['artifact'] if p['name'] == 'runtime')['libwolf_rt'], '2' * 64)
        self.assertEqual(digest.call_count, 6)
        self.assertEqual(sum(len(c.args) == 2 for c in digest.call_args_list), 5)
        runtime.assert_called_once_with(Path('sealed.tar.gz'))
        self.assertFalse(any('/commits/' in path for path in requests), requests)

    def test_runtime_update_changes_only_the_runtime(self):
        # The archive fenrir links is not an oracle input: moving it alone keeps every recorded verdict's identity.
        import tomllib
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        name = 'wolf-rt-9.8.7-x86_64-unknown-linux-musl.tar.gz'
        release = {'assets': [{'name': name, 'browser_download_url': 'https://example.invalid/' + name,
                               'digest': 'sha256:' + '1' * 64}]}
        with patch.object(self.tool, 'stable', return_value=release) as api, \
             patch.object(self.tool, 'download', return_value=Path('sealed.tar.gz')), \
             patch.object(self.tool, 'twice', return_value='1' * 64) as digest, \
             patch.object(self.tool, 'runtime_digest', return_value='2' * 64) as runtime:
            changed = self.tool.repin_runtime(original, '9.8.7')
        api.assert_called_once_with('repos/wolffe-lang/wolf-lang/releases/tags/v9.8.7')
        digest.assert_called_once_with(Path('sealed.tar.gz'), '1' * 64)
        runtime.assert_called_once_with(Path('sealed.tar.gz'))
        before, after = tomllib.loads(original), tomllib.loads(changed)
        for old, new in zip(before['artifact'], after['artifact'], strict=True):
            if old['name'] == 'runtime':
                self.assertEqual(new, dict(old, version='9.8.7', url='https://example.invalid/' + name,
                                           sha256='1' * 64, libwolf_rt='2' * 64))
            else:
                self.assertEqual(old, new)
        import frame
        self.assertEqual(frame.oracle_identity(before), frame.oracle_identity(after))

    def test_runtime_update_refuses_unsealed_inputs(self):
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        with patch.object(self.tool, 'stable') as api, patch.object(self.tool, 'download') as download:
            for version in ('trunk', '../latest', '0.2.48+local'):
                with self.assertRaises(ValueError):
                    self.tool.repin_runtime(original, version)
            with self.assertRaises(ValueError):
                self.tool.repin_runtime(original.replace('name = "runtime"', 'name = "missing-runtime"'), '0.2.48')
        api.assert_not_called()
        download.assert_not_called()

    def test_reference_update_refuses_unsealed_inputs(self):
        from unittest.mock import patch
        original = (ROOT / 'wolf-toolchain.toml').read_text()
        with patch.object(self.tool, 'stable') as api, patch.object(self.tool, 'download') as download:
            for wolf, lupin in (('trunk', '0.1.61'), ('0.2.39', '../latest'), ('0.2.39+local', '0.1.61')):
                with self.assertRaises(ValueError):
                    self.tool.repin_reference(original, wolf, lupin)
        api.assert_not_called()
        download.assert_not_called()
        malformed = original.replace('name = "reference"', 'name = "missing-reference"')
        with patch.object(self.tool, 'stable') as api:
            with self.assertRaises(ValueError):
                self.tool.repin_reference(malformed, '0.2.39', '0.1.61')
        api.assert_not_called()


if __name__ == '__main__':
    (ROOT / 'target').mkdir(exist_ok=True)
    unittest.main()
