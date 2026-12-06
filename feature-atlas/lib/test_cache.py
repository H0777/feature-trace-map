"""Real-filesystem tests. Run with: python3 -B -m unittest -v test_cache"""
import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import atlas_cache as atlas


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='atlas-cache-test-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name).resolve()
        self.root = self.work / 'project'
        self.root.mkdir()
        self.cache = self.work / 'cache'
        self.calls = []

    def put(self, name, data=b'pass\n', root=None):
        path = (root or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def build(self, root, files):
        self.calls.append((root, list(files)))
        return {'nodes': [{'id': f, 'label': 'fixture'} for f in files], 'edges': []}

    def index(self, **kw):
        args: dict[str, Any] = dict(root=self.root, project='fixture', scopes=['src'], cache_base=self.cache,
                    engine_id='fixture-engine-v1', supported={'.py', '.js'}, builder=self.build)
        args.update(kw)
        return atlas.get_index(**args)

    def fingerprint(self, **kw):
        args: dict[str, Any] = dict(root=self.root, scopes=['src'], engine_id='fixture-engine-v1', supported={'.py', '.js'})
        args.update(kw)
        return atlas.current_fingerprint(**args)

    def test_miss_builds_only_named_inputs_in_disposable_snapshot(self):
        self.put('src/alpha.py', b'# first\n')
        self.put('unselected.py')

        def inspect(root, files):
            self.assertTrue(root.is_absolute())
            self.assertNotEqual(root, self.root)
            self.assertEqual(files, ['src/alpha.py'])
            self.assertEqual((root / files[0]).read_bytes(), b'# first\n')
            self.assertFalse((root / 'unselected.py').exists())
            return self.build(root, files)

        graph, meta = self.index(builder=inspect)
        self.assertEqual(graph, {'nodes': [{'id': 'src/alpha.py', 'label': 'fixture'}], 'edges': []})
        self.assertEqual((meta['cache'], meta['files']), ('miss', 1))
        self.assertEqual(meta['rebuild_strategy'], 'full_scope')
        self.assertRegex(meta['fingerprint'], r'^[0-9a-f]{64}$')
        self.assertFalse(self.calls[0][0].exists())

    def test_bound_graph_stamps_cold_and_warm_without_changing_default(self):
        root = self.work / 'café'
        self.put('src/alpha.py', root=root)
        st = root.stat()
        identity = [str(root.resolve(strict=True)), 'fixture', int(st.st_dev), int(st.st_ino)]
        stamp = hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()
        cold, miss = self.index(root=root, bound=True)
        warm, hit = self.index(root=root, bound=True)
        plain, legacy = self.index(root=root)
        self.assertEqual((miss['cache'], hit['cache'], legacy['cache']), ('miss', 'hit', 'hit'))
        self.assertEqual(hit['rebuild_strategy'], 'verified_cache_reuse')
        self.assertEqual(plain, {'nodes': [{'id': 'src/alpha.py', 'label': 'fixture'}], 'edges': []})
        self.assertEqual(cold, {**plain, 'checkout_id': stamp})
        self.assertEqual(warm, cold)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(json.loads(next(self.cache.rglob('index.json')).read_bytes())['graph'], plain)

    def test_sequential_checkouts_with_identical_sources_keep_separate_entries(self):
        next_root = self.work / 'second-checkout'
        for checkout in (self.root, next_root):
            self.put('src/alpha.py', root=checkout)
        first, one = self.index(bound=True)
        peer, two = self.index(root=next_root, bound=True)
        # Both lookups have finished before moving either ordinary checkout.
        self.root.rename(self.work / 'archived-checkout')
        next_root.rename(self.root)
        new, three = self.index(bound=True)
        warm, four = self.index(bound=True)
        self.assertEqual([m['cache'] for m in (one, two, three, four)], ['miss', 'miss', 'miss', 'hit'])
        self.assertEqual(len({m['fingerprint'] for m in (one, two, three, four)}), 1)
        self.assertEqual(len({g['checkout_id'] for g in (first, peer, new)}), 3)
        self.assertEqual(warm, new)
        self.assertEqual(len(self.calls), 3)

    def test_read_only_fingerprint_matches_index_through_scope_edits(self):
        source = self.put('src/one.py', b'# alpha\n')
        other = self.put('extras/one.py', b'# beta\n')
        skipped = self.put('src/note.txt', b'notes\n')

        def tree_state():
            return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self.work.rglob('*')}

        def check(state, **options):
            before = tree_state()
            digest = self.fingerprint(**options)
            self.assertEqual(tree_state(), before)
            _, meta = self.index(**options)
            self.assertEqual((meta['fingerprint'], meta['cache']), (digest, state))
            return digest

        before = tree_state()
        initial = self.fingerprint(scopes=['./src/', 'src'])
        self.assertEqual(tree_state(), before)
        self.assertFalse(self.cache.exists())
        self.assertFalse(self.calls)
        self.assertEqual(check('miss'), initial)
        other.write_bytes(b'# outside this scope\n')
        skipped.write_bytes(b'updated notes\n')
        self.assertEqual(check('hit'), initial)
        source.write_bytes(b'# bravo\n')
        edited = check('miss')
        source.rename(source.with_name('two.py'))
        renamed = check('miss')
        self.put('src/extra.js')
        self.assertEqual(check('hit', supported={'PY'}), renamed)
        with_js = check('miss')
        expanded = check('miss', scopes=['extras', 'src'])
        engine = check('miss', engine_id='fixture-engine-v2')
        self.assertEqual(len({initial, edited, renamed, with_js, expanded, engine}), 6)

    def test_fingerprint_can_require_the_original_checkout(self):
        peer = self.work / 'peer'
        for checkout in (self.root, peer):
            self.put('src/note.py', b'# same bytes\n', root=checkout)
        engine, supported = 'fixture', {'.py'}
        original = self.root.stat()
        digest = atlas.current_fingerprint(self.root, ['src'], engine, supported)
        self.assertEqual(atlas.current_fingerprint(peer, ['src'], engine, supported), digest)
        # Neither root has a project marker: identity takes precedence even for '.'.
        for scopes in (['src'], ['.']):
            with self.subTest(scopes=scopes), self.assertRaisesRegex(ValueError, 'checkout directory changed'):
                atlas.current_fingerprint(peer, scopes, engine, supported, expected_root_stat=original)
        self.assertEqual(atlas.current_fingerprint(self.root, ['src'], engine, supported,
                                                   expected_root_stat=original), digest)

    def test_empty_root_is_not_an_implicit_checkout_for_a_fingerprint(self):
        with self.assertRaisesRegex(ValueError,'nonempty.*root|explicit.*root'):
            self.fingerprint(root='')

    def test_fingerprint_and_index_use_the_same_marked_project_root(self):
        self.put('src/main.py')
        for lookup in (self.fingerprint, self.index):
            with self.subTest(api=lookup.__name__), self.assertRaisesRegex(ValueError, 'project marker'):
                lookup(scopes=['.'])
        self.assertFalse(self.cache.exists())
        self.put('pyproject.toml', b'[project]\nname = "fixture"\n')
        current = self.fingerprint(scopes=['.'])
        _, meta = self.index(scopes=['.'])
        self.assertEqual((meta['files'], meta['fingerprint']), (1, current))

    def test_cache_identity_uses_names_bytes_engine_root_project_and_scope(self):
        source = self.put('src/a.py', b'AA\n')
        original = source.stat()
        one, cold = self.index()
        two, warm = self.index(scopes=['./src/', 'src'])
        self.assertEqual((one, cold['fingerprint']), (two, warm['fingerprint']))
        self.assertEqual((warm['cache'], len(self.calls)), ('hit', 1))
        self.assertTrue(any(p.is_file() for p in self.cache.rglob('*.json')))

        source.write_bytes(b'AB\n')
        os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
        _, edited = self.index()
        source.rename(source.with_name('b.py'))
        _, renamed = self.index()
        _, engine = self.index(engine_id='fixture-engine-v2')
        self.assertEqual({edited['cache'], renamed['cache'], engine['cache']}, {'miss'})
        self.assertEqual(len({cold['fingerprint'], edited['fingerprint'], renamed['fingerprint'], engine['fingerprint']}), 4)
        self.assertEqual(self.index(scopes=['src/b.py'], engine_id='fixture-engine-v2')[1]['cache'], 'miss')
        self.assertEqual(self.index(project='other/id', engine_id='fixture-engine-v2')[1]['cache'], 'miss')
        other = self.work / 'unrelated' / self.root.name
        self.put('src/b.py', b'AB\n', other)
        self.assertEqual(self.index(root=other, engine_id='fixture-engine-v2')[1]['cache'], 'miss')
        self.assertEqual(len(self.calls), 7)


    def test_empty_eligible_selection_does_not_invoke_builder(self):
        self.put('src/readme.txt')
        with self.assertRaisesRegex(ValueError, 'no eligible'):
            self.index()
        self.assertFalse(self.calls)


    def test_selection_budgets_refuse_the_whole_request_even_on_warm_cache(self):
        self.put('src/deep/one.py', b'aaaa')
        self.put('src/deep/two.py', b'bbbb')
        self.put('src/deep/readme.txt')
        self.index()
        limits = [('MAX_FILES', 1, ['src']), ('MAX_FILE_BYTES', 3, ['src']),
                  ('MAX_TOTAL_BYTES', 7, ['src']), ('MAX_ENTRIES', 2, ['src']),
                  ('MAX_DEPTH', 2, ['src']), ('MAX_SCOPES', 1, ['src', 'src/deep/one.py'])]
        for attr, limit, scopes in limits:
            with self.subTest(attr=attr), patch.object(atlas, attr, limit, create=True):
                for lookup in (self.index, self.fingerprint):
                    with self.subTest(api=lookup.__name__), self.assertRaisesRegex(ValueError, 'limit'):
                        lookup(scopes=scopes)
        self.assertEqual(len(self.calls), 1)


    def test_snapshot_is_read_only_and_persistent_cache_is_private(self):
        source = self.put('src/nested/deep/app.py', b'# unique raw fixture 9831\n')
        before = source.stat()

        def inspect(root, files):
            paths = [root, *root.rglob('*')]
            for p in paths:
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o500 if p.is_dir() else 0o400)
            self.assertNotEqual(source.stat().st_ino, (root / files[0]).stat().st_ino)
            return self.build(root, files)

        old_umask = os.umask(0)
        try:
            self.index(builder=inspect)
        finally:
            os.umask(old_umask)
        for p in [self.cache, *self.cache.rglob('*')]:
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o700 if p.is_dir() else 0o600)
            if p.is_file():
                self.assertNotIn(b'unique raw fixture', p.read_bytes())
        self.assertEqual((source.stat().st_mode, source.stat().st_mtime_ns),
                         (before.st_mode, before.st_mtime_ns))


    def test_only_normalized_graph_is_cached_without_raw_fields_or_temp_paths(self):
        raw = '# source text that must not persist 93c7\n'
        self.put('src/a.py', raw.encode())

        def tagged(root, files):
            return {'nodes': [{'id': 'A', 'path': str(root / files[0]), 'rawSource': raw,
                               'attributes': {'kind': 'class', 'docstring': raw}}],
                    'edges': [{'source': 'A', 'target': 'B', 'snippet': raw}], 'engine_log': raw}

        expected = {'nodes': [{'id': 'A', 'path': 'src/a.py', 'attributes': {'kind': 'class'}}],
                    'edges': [{'source': 'A', 'target': 'B'}]}
        self.assertEqual(self.index(builder=tagged)[0], expected)
        self.assertEqual(self.index()[0], expected)
        for p in self.cache.rglob('*'):
            if p.is_file():
                self.assertNotIn(b'must not persist', p.read_bytes())
                self.assertNotIn(b'snapshot-', p.read_bytes())


    def test_invalid_or_failing_build_never_serves_stale_graph_and_cleans_snapshot(self):
        source = self.put('src/a.py')
        self.index()
        index = next(self.cache.rglob('*.json'))
        initial = index.read_bytes()
        source.write_bytes(b'# changed')

        def fail(root, files):
            self.assertTrue((root / files[0]).is_file())
            raise RuntimeError('fixture parser failed')

        with self.assertRaisesRegex(RuntimeError, 'fixture parser failed'):
            self.index(builder=fail)
        for invalid in ({}, {'nodes': [], 'edges': {}}, {'nodes': [object()], 'edges': []}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.index(builder=lambda *_: invalid)
        self.assertFalse(list(self.cache.rglob('snapshot-*')))
        self.assertEqual(index.read_bytes(), initial)
        with index.open('rb') as old_handle:
            self.assertEqual(self.index()[1]['cache'], 'miss')
            self.assertEqual(old_handle.read(), initial)  # replacement was atomic, not truncation
        self.assertEqual(self.index()[1]['cache'], 'hit')


    def test_identity_is_required_and_engine_suffix_spelling_is_normalized(self):
        self.put('src/a.py')
        for kwargs in [{'project': ''}, {'project': None}, {'engine_id': ' '}, {'engine_id': None}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.index(**kwargs)
        self.assertEqual(self.index(supported={'PY'})[1]['files'], 1)
        self.assertEqual(len(self.calls), 1)


if __name__ == '__main__':
    unittest.main()
