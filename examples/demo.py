"""Exercise the portable CLI in a disposable, synthetic project."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

CLI = Path(__file__).resolve().parents[1] / 'scripts' / 'map.py'
BASELINE = '# Example map\n\n```mermaid\nflowchart LR\n  BOOKING["الحجز"]\n  NOTICES["الإشعارات"]\n```\n'
RECORD = {'id': 'visit-reminder', 'title': 'تذكير قبل الموعد',
          'links': ['@BOOKING', '@NOTICES'], 'status': 'planned'}


def run(root, action, token=None, record=None):
    args = [sys.executable, str(CLI), action, '--project', 'demo', '--map', 'feature-map.md']
    if token is not None:
        args.extend(['--expect', token])
    result = subprocess.run(args, cwd=root, check=True, stdout=subprocess.PIPE,
                            input=json.dumps(record, ensure_ascii=False).encode('utf-8') if record else None)
    return json.loads(result.stdout)


def main():
    with tempfile.TemporaryDirectory(prefix='living-map-demo-') as tmp:
        root = Path(tmp)
        path = root / 'feature-map.md'
        path.write_bytes(BASELINE.encode('utf-8'))
        initial = run(root, 'read')
        initialized = run(root, 'init', initial['token'])
        run(root, 'apply', initialized['token'], RECORD)
        saved = run(root, 'check')
        expected = {target: [RECORD['id']] for target in RECORD['links']}
        if saved['revision'] != 1 or saved['incoming'] != expected:
            raise RuntimeError('Demo did not preserve both links')
        map_text = path.read_text(encoding='utf-8')
        if not map_text.startswith(BASELINE):
            raise RuntimeError('Demo modified the baseline diagram')
        summary = json.dumps({k: saved[k] for k in ('revision', 'features', 'incoming')},
                             ensure_ascii=False, indent=2)
        sys.stdout.buffer.write((summary + '\n\n' + map_text).encode('utf-8'))


if __name__ == '__main__':
    main()
