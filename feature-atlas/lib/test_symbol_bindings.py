"""Explicit symbol links in a synthetic checkout; no source execution."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import symbol_bindings


class SymbolBindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='atlas-binding-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.row = {'feature': 'booking', 'file': 'src/booking.py', 'label': 'confirm_booking()',
                    'kind': 'callable', 'line': 3}

    def load(self, name='bindings.json'):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            return symbol_bindings.load(fd, name)
        finally:
            os.close(fd)

    def put(self, **overrides):
        doc = dict(version=1, bindings=[{**self.row, **overrides}])
        (self.root / 'bindings.json').write_text(json.dumps(doc))

    def test_exact_explicit_binding(self):
        self.put()
        self.assertEqual(self.load(), {'booking': self.row})

    def test_ambiguous_or_malformed_sidecar_is_rejected(self):
        self.put()
        target = self.root / 'bindings.json'
        for bad in (b'{"version":1,"version":1,"bindings":[]}',
                    json.dumps({'version': 1, 'bindings': [self.row, self.row]}).encode(),
                    json.dumps({'version': 1, 'bindings': [{**self.row, 'file': '../other.py'}]}).encode(),
                    json.dumps({'version': 1, 'bindings': [{**self.row, 'line': 0}]}).encode(),
                    json.dumps({'version': 1, 'bindings': [{**self.row, 'extra': 'no'}]}).encode()):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                target.write_bytes(bad)
                self.load()
        target.write_bytes(b' ' * 65537)
        with self.assertRaises(ValueError):
            self.load()

    def test_refuses_symlink_and_hardlink_as_well_as_parent_path(self):
        self.put()
        (self.root / 'shortcut').symlink_to('bindings.json')
        with self.assertRaises((ValueError, OSError)):
            self.load('shortcut')
        os.link(self.root / 'bindings.json', self.root / 'hardlink')
        with self.assertRaises(ValueError):
            self.load('bindings.json')
        with self.assertRaises(ValueError):
            self.load('../bindings.json')


if __name__ == '__main__':
    unittest.main()
