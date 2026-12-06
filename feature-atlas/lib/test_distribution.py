"""Contracts for the repository distribution, not a machine's installed copy."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parent
DEMO = REPO / 'examples' / 'booking'


class DistributionTests(unittest.TestCase):
    def test_optional_runner_template_checks_its_host_architecture(self):
        template=(PACKAGE/'ci/manual-validation.yml').read_text()
        self.assertIn('runs-on: macos-15',template)
        self.assertIn('test "$(uname -m)" = arm64',template)
        self.assertIn('platform.machine() == "arm64"',template)

    def test_native_engine_is_the_repositorys_original(self):
        original = REPO / 'scripts' / 'map.py'
        atlas_import = PACKAGE / 'lib' / 'living_map.py'
        self.assertTrue(atlas_import.is_file(), 'missing reference to the original map engine')
        self.assertTrue(atlas_import.samefile(original), 'do not maintain a second copy of the map engine')

    def test_launcher_reads_shipped_example_from_another_directory(self):
        launcher = PACKAGE / 'bin' / 'feature-atlas'
        self.assertTrue(os.access(launcher, os.X_OK), 'missing executable repository launcher')
        with tempfile.TemporaryDirectory() as tmp:
            temp = str(Path(tmp).resolve())
            ran = subprocess.run([str(launcher), 'check', '--root', str(DEMO)], cwd=temp,
                                 env={'HOME': temp, 'TMPDIR': temp, 'PATH': '/usr/bin:/bin'},
                                 capture_output=True, text=True, timeout=20)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            model = json.loads(ran.stdout)
            self.assertEqual((model['project'], model['revision'], model['counts']['features']),
                             ('atlas-demo', 3, 3))

    def test_booking_example_traces_real_call_and_reverse_impact_without_writes(self):
        launcher = str(PACKAGE / 'bin' / 'feature-atlas')
        def snapshot():
            return {p.relative_to(DEMO): p.read_bytes() for p in DEMO.rglob('*') if p.is_file()}
        before = snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            temp = str(Path(tmp).resolve())
            def query(command, *args):
                ran = subprocess.run([launcher, command, '--root', str(DEMO), '--scope', 'src', *args],
                                     env={'HOME': temp, 'TMPDIR': temp, 'PATH': '/usr/bin:/bin'}, cwd=temp,
                                     capture_output=True, text=True, timeout=45)
                self.assertEqual(ran.returncode, 0, ran.stderr)
                return json.loads(ran.stdout)
            trace = query('trace', '--feature', 'confirm-booking')
            exact = query('trace', '--feature', 'confirm-booking', '--bindings', 'feature-atlas-symbols.json')
            impact = query('impact', '--file', 'src/notices.py')
            proposal = query('trace', '--feature', 'reminder-plan')
        self.assertEqual((trace['graph']['cache'], impact['graph']['cache']), ('miss', 'hit'))
        calls = {(rel['source']['label'], rel['source']['file'], rel['target']['label'], rel['target']['file'])
                 for rel in trace['result']['code_relations'] if rel['relation'] == 'calls'}
        self.assertIn(('confirm_booking()', 'src/booking.py', 'send_notice()', 'src/notices.py'), calls)
        self.assertEqual(exact['result']['evidence']['binding'], 'recorded_symbol')
        self.assertEqual(exact['result']['evidence']['symbol_count'], 1)
        r = impact['result']
        self.assertEqual((r['direct_features'], r['one_hop_features'], r['product_dependents']),
                         (['notice-delivery'], ['confirm-booking'], ['reminder-plan']))
        self.assertEqual(proposal['result']['product']['status'], 'planned')
        self.assertEqual(proposal['result']['evidence']['symbols'], [])
        self.assertFalse(any(x['result']['acceptance_proven'] for x in (trace, impact, proposal)))
        self.assertEqual(before, snapshot())


if __name__ == '__main__':
    unittest.main()
