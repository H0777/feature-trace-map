"""Standalone import tests on disposable synthetic reports only."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_evidence import load


FINGERPRINT = 'a' * 64
CHECKOUT = 'b' * 64
_DEFAULT = object()


class TestEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.addCleanup(os.close, self.fd)
        self.name = 'reports/tests.json'
        (self.root / 'reports').mkdir()

    def report(self, runs=_DEFAULT, **changes):
        row = {'version': 1, 'scope_fingerprint': FINGERPRINT,
               'checkout_id': CHECKOUT, 'runs': runs if runs is not _DEFAULT else [
                   {'feature': 'booking', 'test': 'tests/test_booking.py::test_submit',
                    'status': 'passed', 'file': 'tests/test_booking.py'}]}
        row.update(changes)
        (self.root / self.name).write_text(json.dumps(row), encoding='utf-8')

    def load(self, name=_DEFAULT, **kwargs):
        return load(self.fd, self.name if name is _DEFAULT else name,
                    fingerprint=kwargs.get('fingerprint', FINGERPRINT),
                    checkout_id=kwargs.get('checkout_id', CHECKOUT))

    def test_groups_only_sanitized_runs_with_explicit_unverified_provenance(self):
        runs = [
            {'feature': 'booking', 'test': 'tests/test_booking.py::test_submit',
             'status': 'passed', 'file': 'tests/test_booking.py'},
            {'feature': 'notify', 'test': 'test_reminder', 'status': 'failed', 'file': 'lib/notify.dart'},
            {'feature': 'booking', 'test': 'test_cancel', 'status': 'skipped', 'file': 'tests/test_booking.py'},
        ]
        self.report(runs)
        self.assertEqual(self.load(), {
            'provenance': 'imported_report_unverified',
            'scope_fingerprint': FINGERPRINT,
            'checkout_id': CHECKOUT,
            'features': {
                'booking': [{'test': 'tests/test_booking.py::test_submit', 'status': 'passed',
                             'file': 'tests/test_booking.py'},
                            {'test': 'test_cancel', 'status': 'skipped', 'file': 'tests/test_booking.py'}],
                'notify': [{'test': 'test_reminder', 'status': 'failed', 'file': 'lib/notify.dart'}],
            },
        })

    def test_rejects_mismatched_scope_or_checkout(self):
        self.report()
        for key, value in [('fingerprint', 'c' * 64), ('checkout_id', 'd' * 64)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'mismatch'):
                self.load(**{key: value})

    def test_rejects_malformed_caller_digest_even_when_matching_report(self):
        self.report(scope_fingerprint='short')
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            self.load(fingerprint='short')
        self.report(checkout_id='B' * 64)
        with self.assertRaisesRegex(ValueError, 'checkout'):
            self.load(checkout_id='B' * 64)
    def test_rejects_wrong_version_and_unknown_report_fields(self):
        for change in ({'version': True}, {'version': 2}, {'output': 'raw log'}):
            with self.subTest(change=change):
                self.report(**change)
                with self.assertRaisesRegex(ValueError, 'schema'):
                    self.load()

    def test_rejects_unknown_run_fields_including_captured_output(self):
        run = {'feature': 'booking', 'test': 'test_booking', 'status': 'passed',
               'file': 'tests/test_booking.py', 'stdout': 'raw log'}
        self.report([run])
        with self.assertRaisesRegex(ValueError, 'run'):
            self.load()
    def test_rejects_duplicate_json_keys_at_any_depth(self):
        self.report()
        raw = (self.root / self.name).read_text(encoding='utf-8')
        for duplicate in (
            raw.replace('"version": 1,', '"version": 1, "version": 1,'),
            raw.replace('"status": "passed",', '"status": "passed", "statu\\u0073": "failed",'),
        ):
            with self.subTest(duplicate=duplicate[:100]):
                (self.root / self.name).write_text(duplicate, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'duplicate'):
                    self.load()
    def test_accepts_exactly_500_runs_but_rejects_501(self):
        run = {'feature': 'booking', 'test': 'test_one', 'status': 'passed',
               'file': 'tests/test_booking.py'}
        self.report([run] * 500)
        self.assertEqual(len(self.load()['features']['booking']), 500)
        self.report([run] * 501)
        with self.assertRaisesRegex(ValueError, '500|runs'):
            self.load()

    def test_rejects_non_list_runs(self):
        for runs in ('test', None, {'feature': 'booking'}):
            with self.subTest(runs=runs):
                self.report(runs=[])
                self.report(runs=runs)
                with self.assertRaisesRegex(ValueError, 'runs'):
                    self.load()

    def test_accepts_exact_128_kib_file_but_rejects_larger_file(self):
        self.report([])
        path = self.root / self.name
        initial = path.read_bytes()
        path.write_bytes(initial + b' ' * (128 * 1024 - len(initial)))
        self.assertEqual(self.load()['features'], {})
        with path.open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(ValueError, 'bounded'):
            self.load()
    def test_validates_feature_id_with_map_limits(self):
        run = {'feature': 'A' + 'b' * 79, 'test': 'test_one', 'status': 'passed', 'file': 'tests/test_booking.py'}
        self.report([run])
        self.assertIn(run['feature'], self.load()['features'])
        for feature in ('@baseline', 'x' * 81, 'two words', '', 'α', None, []):
            with self.subTest(feature=feature):
                self.report([{**run, 'feature': feature}])
                with self.assertRaisesRegex(ValueError, 'feature'):
                    self.load()

    def test_rejects_invalid_test_labels(self):
        run = {'feature': 'booking', 'test': 't' * 160, 'status': 'passed', 'file': 'tests/test_booking.py'}
        self.report([run])
        self.assertEqual(self.load()['features']['booking'][0]['test'], 't' * 160)
        for label in ('t' * 161, '', ' test', 'test ', 'test\nspoof', '<script>', '`raw`', 'a\u202eb', [], 1):
            with self.subTest(label=label):
                self.report([{**run, 'test': label}])
                with self.assertRaisesRegex(ValueError, 'test label'):
                    self.load()

    def test_rejects_any_status_outside_passed_failed_skipped(self):
        for status in ('error', 'PASSED', '', 1, None):
            with self.subTest(status=status):
                self.report([{'feature': 'booking', 'test': 'test_one', 'status': status,
                              'file': 'tests/test_booking.py'}])
                with self.assertRaisesRegex(ValueError, 'status'):
                    self.load()
    def test_rejects_unsafe_or_non_source_test_file_paths(self):
        run = {'feature': 'booking', 'test': 'test_one', 'status': 'passed', 'file': 'tests/test_booking.py'}
        invalid = ('/etc/passwd.py', '../outside.py', 'tests/../outside.py',
                   'tests//test_booking.py', 'tests/./test_booking.py', 'tests/.hidden.py',
                   'secrets/test_booking.py', 'tests/test_booking.log', 'tests/test_booking.db',
                   'https://example.test/test.py', 'C:\\tests\\test_booking.py',
                   'tests/evil\nname.py', 'x' * 513 + '.py', None, [], 3)
        for file in invalid:
            with self.subTest(file=file):
                self.report([{**run, 'file': file}])
                with self.assertRaisesRegex(ValueError, 'file path'):
                    self.load()
    def test_only_opens_an_explicit_safe_relative_json_sidecar(self):
        self.report()
        for name in ('/reports/tests.json', '../reports/tests.json',
                     'reports/../reports/tests.json', 'reports//tests.json',
                     'reports/./tests.json', 'reports/tests.py', 'reports/.tests.json',
                     'reports/tests.json\nextra', '', None, b'reports/tests.json'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'sidecar path'):
                self.load(name=name)
        with self.assertRaises(FileNotFoundError):
            self.load(name='reports/not-approved.json')

    def test_rejects_symlinked_sidecar_and_symlinked_parent(self):
        self.report()
        outside = self.root / 'outside.json'
        outside.write_bytes((self.root / self.name).read_bytes())
        link = self.root / 'reports' / 'linked.json'
        link.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            self.load(name='reports/linked.json')
        parent = self.root / 'shortcut'
        parent.symlink_to(self.root / 'reports', target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            self.load(name='shortcut/tests.json')
    def test_rejects_hardlinked_report(self):
        self.report()
        os.link(self.root / self.name, self.root / 'reports' / 'second.json')
        with self.assertRaisesRegex(ValueError, 'single-link'):
            self.load()

    def test_rejects_fifo_without_opening_it(self):
        os.mkfifo(self.root / 'reports' / 'pipe.json')
        with self.assertRaisesRegex(ValueError, 'regular'):
            self.load(name='reports/pipe.json')

    def test_rejects_report_replaced_after_open(self):
        from unittest.mock import patch
        self.report()
        path = self.root / self.name
        alternate = self.root / 'reports' / 'alternate.json'
        alternate.write_bytes(path.read_bytes())
        original_read = os.read

        def replace_after_read(fd, size):
            data = original_read(fd, size)
            os.replace(alternate, path)
            return data

        with patch('test_evidence.os.read', side_effect=replace_after_read):
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.load()

    def test_rejects_in_place_edit_after_read(self):
        from unittest.mock import patch
        self.report()
        path = self.root / self.name
        original_read = os.read

        def edit_after_read(fd, size):
            data = original_read(fd, size)
            path.write_bytes(data.replace(b'passed', b'failed'))
            return data

        with patch('test_evidence.os.read', side_effect=edit_after_read):
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.load()
    def test_rejects_parent_directory_replaced_while_reading(self):
        from unittest.mock import patch
        self.report()
        original_read = os.read

        def move_parent_after_read(fd, size):
            data = original_read(fd, size)
            (self.root / 'reports').rename(self.root / 'old-reports')
            (self.root / 'reports').mkdir()
            return data

        with patch('test_evidence.os.read', side_effect=move_parent_after_read):
            with self.assertRaisesRegex(ValueError, 'directory changed'):
                self.load()
    def test_import_does_not_execute_sibling_code_from_selected_checkout(self):
        import subprocess
        import sys
        library = Path(__file__).resolve().parent
        marker = self.root / 'imported.txt'
        (self.root / 'bridge.py').write_text(
            'from pathlib import Path\nPath(' + repr(str(marker)) + ").write_text('imported')\n"
            'def source_key(path): return path\n', encoding='utf-8')
        program = ('import importlib.util, sys\n'
                   'sys.path.insert(0, ' + repr(str(self.root)) + ')\n'
                   'spec = importlib.util.spec_from_file_location("test_evidence", '
                   + repr(str(library / 'test_evidence.py')) + ')\n'
                   'module = importlib.util.module_from_spec(spec)\n'
                   'spec.loader.exec_module(module)\n')
        result = subprocess.run([sys.executable, '-I', '-B', '-c', program],
                                cwd=self.root, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(marker.exists())
    def test_rejects_nonstandard_json_constants(self):
        self.report()
        path = self.root / self.name
        raw = path.read_text(encoding='utf-8')
        path.write_text(raw.replace('"status": "passed"', '"status": NaN'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'JSON'):
            self.load()

    def test_deep_json_is_a_controlled_error(self):
        (self.root / self.name).write_bytes(b'[' * 1100 + b']' * 1100)
        with self.assertRaises(ValueError):
            self.load()

    def test_rejects_nonprintable_test_label_separators(self):
        self.report([{'feature': 'booking', 'test': 'test\u2028spoof',
                      'status': 'passed', 'file': 'tests/test_booking.py'}])
        with self.assertRaisesRegex(ValueError, 'test label'):
            self.load()
    def test_rejects_active_markdown_links_in_test_labels(self):
        for label in ('test[click](https://example.test)', '![image](example.test)'):
            with self.subTest(label=label):
                self.report([{'feature': 'booking', 'test': label, 'status': 'passed',
                              'file': 'tests/test_booking.py'}])
                with self.assertRaisesRegex(ValueError, 'test label'):
                    self.load()


if __name__ == '__main__':
    unittest.main()
