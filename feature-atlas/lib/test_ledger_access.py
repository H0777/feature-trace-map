"""Rooted ledger contracts, using only disposable local projects."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'fixture-é'
        self.root.mkdir()

    def test_public_ledger_requires_the_caller_to_name_the_checkout(self):
        import ledger_access as ledger
        # No checkout read or map operation is needed to reject an empty selector.
        with self.assertRaisesRegex(ValueError,'root|directory'):
            ledger.project_id('', 'Demo')

    def test_read_missing_projects_and_map_slots_have_distinct_bound_tokens(self):
        import ledger_access as ledger
        before = Path.cwd()
        path = 'docs/feature-map.md'
        a = ledger.operate(self.root, 'demo', path, 'read')
        st = self.root.stat()
        identity = json.dumps([str(self.root), 'demo', st.st_dev, st.st_ino],
                              ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        expected_id = hashlib.sha256(identity).hexdigest()
        self.assertEqual(ledger.project_id(self.root, 'demo'), expected_id)
        self.assertEqual(a, dict(project='demo', initialized=False, features={}, incoming={},
                                 anchors={'@project': 'demo'}, revision=0, token=a['token'],
                                 checkout_id=expected_id, map_digest='missing'))
        self.assertRegex(a['token'], r'^fa1:[0-9a-f]{64}$')
        self.assertEqual(a, ledger.operate(self.root, 'demo', './' + path, 'read'))
        with self.assertRaisesRegex(ValueError, 'parent directory does not exist'):
            ledger.operate(self.root, 'demo', path, 'init', expect=a['token'])
        with self.assertRaisesRegex(ValueError, 'not initialized'):
            ledger.operate(self.root, 'demo', path, 'check')
        other = self.root.parent / 'other'
        other.mkdir()
        tokens = [ledger.operate(root, project, slot, 'read')['token']
                  for root, project, slot in ((other, 'demo', path), (self.root, 'Other', path),
                                              (self.root, 'demo', 'ELSE.md'))]
        self.assertEqual(len(set([a['token'], *tokens])), 4)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(Path.cwd(), before)

    def test_init_matches_native_bytes_and_reuses_unchanged_revision(self):
        import ledger_access as ledger
        base = b'# Existing\r\n\r\n```mermaid\r\nflowchart LR\r\n  page["Page"]\r\n```\r\n'
        for name, initial in [('NEW.md', None), ('EXISTING.md', base)]:
            with self.subTest(name=name):
                path = self.root / name
                twin = self.root / ('NATIVE-' + name)
                if initial is not None:
                    path.write_bytes(initial)
                    twin.write_bytes(initial)
                    path.chmod(0o640)
                old = ledger.operate(self.root, 'Demo', name, 'read')
                with self.assertRaises(ValueError):
                    ledger.operate(self.root, 'Demo', name, 'init', expect=old['map_digest'])
                self.assertEqual(path.read_bytes() if path.exists() else None, initial)
                current = ledger.operate(self.root, 'Demo', name, 'init', expect=old['token'])
                subprocess.run([sys.executable, '-IB', str(HERE / 'living_map.py'), 'init', '--project',
                                'Demo', '--map', twin.name, '--expect', old['map_digest']],
                               cwd=self.root, check=True, capture_output=True)
                self.assertEqual(path.read_bytes(), twin.read_bytes())
                self.assertTrue(current['initialized'])
                self.assertEqual(current['revision'], 0)
                self.assertEqual(current['map_digest'], hashlib.sha256(path.read_bytes()).hexdigest())
                self.assertEqual(current, ledger.operate(self.root, 'Demo', name, 'check'))
                previous_inode = path.stat().st_ino
                self.assertEqual(current, ledger.operate(self.root, 'Demo', name, 'init', expect=current['token']))
                self.assertEqual(previous_inode, path.stat().st_ino)
                if initial is not None:
                    self.assertEqual(current['anchors']['@page'], 'Page')
                    self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_apply_replays_native_revisions_and_returns_the_committed_model(self):
        import ledger_access as ledger
        (self.root / 'docs').mkdir()
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'note.py').write_text('# Evidence fixture.\n', encoding='utf-8')
        path = self.root / 'docs' / 'MAP.md'
        path.write_bytes(b'# Project\r\n```mermaid\r\nflowchart LR\r\n  page["Page"]\r\n```\r\n')

        def op(cmd, **options):
            return ledger.operate(self.root, 'Demo', 'docs/MAP.md', cmd, **options)

        current = op('init', expect=op('read')['token'])
        draft = dict(id='draft', title='A plan', links=['@project', '@page'], status='planned')
        first = op('apply', expect=current['token'], record=draft)
        self.assertEqual(first['features']['draft']['links'], ['@page', '@project'])
        source = dict(id='note', title='ملاحظة', links=['draft', '@project'], status='source', source='src/note.py')
        second = op('apply', expect=first['token'], record=source)
        self.assertEqual((first['revision'], second['revision']), (1, 2))
        self.assertEqual(second['incoming'], {'@page': ['draft'], '@project': ['draft', 'note'], 'draft': ['note']})
        self.assertEqual(second['features']['note'], dict(source, links=['@project', 'draft']))
        saved = path.read_bytes()
        self.assertNotIn(b'\n', saved.replace(b'\r\n', b''))
        self.assertEqual(second['map_digest'], hashlib.sha256(saved).hexdigest())
        checked = subprocess.run([sys.executable, '-IB', str(HERE / 'living_map.py'), 'check', '--project',
                                  'Demo', '--map', 'docs/MAP.md'], cwd=self.root, check=True, capture_output=True)
        native = json.loads(checked.stdout)
        self.assertEqual(native.pop('token'), second['map_digest'])
        self.assertEqual(native, {k: second[k] for k in native})
        for invalid in (None, [], json.dumps(source), dict(source, links=['unknown'])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                op('apply', expect=second['token'], record=invalid)
        with self.assertRaises(ValueError):
            op('apply', expect=first['token'], record=draft)
        self.assertEqual(second, op('apply', expect=second['token'], record=source))
        self.assertEqual(second, op('check'))
        self.assertEqual(saved, path.read_bytes())
        self.assertEqual([p.name for p in path.parent.iterdir()], ['MAP.md'])

    def test_requested_source_snapshot_is_checked_under_native_lock_even_for_noop(self):
        import ledger_access as ledger
        # Install the *same* worker beside a deterministic test dependency. No
        # checkout-supplied module is loaded and no timing or concurrency is used.
        tools = self.root.parent / 'fixture-tools'
        tools.mkdir()
        for filename in ('ledger_access.py', 'living_map.py'):
            shutil.copyfile(HERE / filename, tools / filename)
        (tools / 'atlas_cache.py').write_text('''\
import hashlib, os, sys
from pathlib import Path
def current_fingerprint(root, scopes, engine_id, extensions, *, expected_root_stat):
    assert sys.flags.isolated and sys.dont_write_bytecode and str(root) not in sys.path
    assert root == Path.cwd() and scopes == ['src'] and engine_id == 'fixture'
    assert extensions == {'.py'} and isinstance(extensions, set)
    assert (root / 'MAP.md.living-map.lock').read_text() == str(os.getpid())
    with Path(__file__).with_name('calls').open('a') as log:
        log.write('verified\\n')
    return hashlib.sha256((root / 'src' / 'note.py').read_bytes()).hexdigest()
''', encoding='utf-8')
        (self.root / 'src').mkdir()
        text = b'# Source fixture.\n'
        (self.root / 'src' / 'note.py').write_bytes(text)
        row = dict(id='note', title='Note', links=['@project'], status='source', source='src/note.py')
        snapshot = dict(scopes=['src'], extensions=['.py'], engine_id='fixture', fingerprint=hashlib.sha256(text).hexdigest())
        stale = dict(snapshot, fingerprint='0' * 64)

        def op(cmd, **options):
            return ledger.operate(self.root, 'Demo', 'MAP.md', cmd, **options)

        with patch.object(ledger, '_SCRIPT', tools / 'ledger_access.py'):
            original = op('init', expect=op('read')['token'])
            before = (self.root / 'MAP.md').read_bytes()
            self.assertFalse((tools / 'calls').exists())
            with self.assertRaisesRegex(ValueError, 'fingerprint'):
                op('apply', expect=original['token'], record=row, snapshot=stale)
            self.assertEqual(before, (self.root / 'MAP.md').read_bytes())
            committed = op('apply', expect=original['token'], record=row,
                           snapshot=dict(snapshot, extensions=frozenset({'.py'})))
            self.assertEqual(committed['revision'], 1)
            with self.assertRaisesRegex(ValueError, 'fingerprint'):
                op('apply', expect=committed['token'], record=row, snapshot=stale)
            self.assertEqual(committed, op('apply', expect=committed['token'], record=row))
            self.assertEqual(committed, op('check'))
            self.assertEqual((tools / 'calls').read_text().splitlines(), ['verified'] * 3)

    def test_identical_markdown_needs_its_own_project_checkout_and_path_expect(self):
        import ledger_access as ledger
        other = self.root.parent / 'another-checkout'
        other.mkdir()
        baseline = b'# Notes\n'
        for path in (self.root / 'MAP.md', self.root / 'SECOND.md', other / 'MAP.md'):
            path.write_bytes(baseline)
        read = ledger.operate(self.root, 'Demo', 'MAP.md', 'read')
        for root, project, slot in ((other, 'Demo', 'MAP.md'), (self.root, 'Second', 'MAP.md'),
                                    (self.root, 'Demo', 'SECOND.md')):
            with self.subTest(root=root, project=project, slot=slot):
                model = ledger.operate(root, project, slot, 'read')
                self.assertEqual(model['map_digest'], read['map_digest'])
                self.assertNotEqual(model['token'], read['token'])
                # A token for a different slot should not create even a transient
                # lock in this directory. Use a fixed mtime, not a timing test.
                os.utime(root, (1_600_000_000, 1_600_000_000))
                directory_mtime = root.stat().st_mtime_ns
                with self.assertRaisesRegex(ValueError, 'stale map'):
                    ledger.operate(root, project, slot, 'init', expect=read['token'])
                self.assertEqual((root / slot).read_bytes(), baseline)
                self.assertEqual(root.stat().st_mtime_ns, directory_mtime)

    def test_native_writer_lock_is_left_to_its_owner_and_does_not_block_reads(self):
        import ledger_access as ledger
        import living_map as native
        path = self.root / 'MAP.md'
        lock = self.root / 'MAP.md.living-map.lock'
        with native.guard(path):
            existing = lock.stat()
            before = ledger.operate(self.root, 'Demo', path.name, 'read')
            with self.assertRaisesRegex(ValueError, 'living-map.lock'):
                ledger.operate(self.root, 'Demo', path.name, 'init', expect=before['token'])
            self.assertTrue(os.path.samestat(existing, lock.stat()))
            self.assertEqual(lock.read_text(), str(os.getpid()))
            self.assertFalse(path.exists())
        self.assertTrue(ledger.operate(self.root, 'Demo', path.name, 'init', expect=before['token'])['initialized'])
        self.assertFalse(lock.exists())

    def test_only_plain_bounded_single_link_markdown_is_a_map(self):
        import ledger_access as ledger
        ordinary = self.root / 'ordinary.md'
        ordinary.write_bytes(b'# Notes\n')
        linked = self.root / 'linked.md'
        os.link(ordinary, linked)
        (self.root / 'directory.md').mkdir()
        (self.root / 'binary.md').write_bytes(b'not\x00markdown')
        (self.root / 'notes.txt').write_text('Plain text, not a Markdown target.')
        with (self.root / 'large.md').open('wb') as f:
            f.truncate(16 << 20)
        for name in ('ordinary.md', 'linked.md', 'directory.md', 'binary.md', 'notes.txt', 'large.md'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ledger.operate(self.root, 'Demo', name, 'read')
        self.assertEqual(ordinary.read_bytes(), b'# Notes\n')


if __name__ == '__main__':
    unittest.main()
