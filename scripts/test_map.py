"""Living map CLI acceptance; only temporary synthetic projects are written."""
import concurrent.futures
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().with_name('map.py')
HEADER='# Test\n\n```mermaid\nflowchart TB\n  VISIT["Visit"]\n  INBOX["Inbox"]\n```\n'
def call(root, cmd, token=None, payload=None, project='demo', path='map.md'):
    args=[sys.executable,str(SCRIPT),cmd,'--map',path,'--project',project]
    if token is not None: args+=['--expect',token]
    return subprocess.run(args,input=json.dumps(payload,ensure_ascii=False) if payload is not None else '',cwd=root,capture_output=True,text=True,encoding='utf-8')
def ok(r):
    assert r.returncode==0,(r.stdout,r.stderr)
    return json.loads(r.stdout)
def add(key='reminder',links=None):return {'id':key,'title':'تذكير قبل الموعد','links':links if links is not None else ['@VISIT','@INBOX'],'status':'planned'}

class MapTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name);self.file=self.root/'map.md';self.file.write_text(HEADER,encoding='utf-8')
        self.rev=ok(call(self.root,'init',ok(call(self.root,'read'))['token']))['token']
    def save(self,row):return ok(call(self.root,'apply',self.rev,row))
    def test_shared_read_edit_reopen(self):
        one=self.save(add());self.rev=one['token'];self.assertEqual(one['revision'],1)
        self.assertEqual(ok(call(self.root,'read'))['incoming']['@INBOX'],['reminder'])
        newer=add(links=['@VISIT']);newer['title']='Visit notice';self.save(newer)
        current=ok(call(self.root,'check'));self.assertEqual(current['revision'],2);self.assertNotIn('@INBOX',current['incoming']);self.assertEqual(current['incoming']['@VISIT'],['reminder'])
        text=self.file.read_text(encoding='utf-8');self.assertTrue(text.startswith(HEADER));self.assertIn('Visit notice',text);self.assertIn('تذكير قبل الموعد',text)
    def test_invalid_writes_preserve_bytes(self):
        before=self.file.read_bytes()
        for row in (add(links=['@NOPE']),add(links=['absent']),add(links=['reminder']),add(links=[]),dict(add(),status='source'),dict(add(),typo=True)):
            self.assertNotEqual(call(self.root,'apply',self.rev,row).returncode,0,row);self.assertEqual(before,self.file.read_bytes())
        self.assertNotEqual(call(self.root,'apply',self.rev,add(),project='another').returncode,0);self.assertEqual(before,self.file.read_bytes())
    def test_source_and_noop(self):
        (self.root/'example.txt').write_text('fixture',encoding='utf-8');row=dict(add(),status='source',source='example.txt');self.rev=self.save(row)['token'];before=self.file.read_bytes();result=self.save(row)
        self.assertEqual(result['revision'],1);self.assertEqual(before,self.file.read_bytes());self.assertFalse(call(self.root,'check').returncode)
    def test_race_and_relocation(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool: results=list(pool.map(lambda k:call(self.root,'apply',self.rev,add(k)),['first','second']))
        self.assertEqual(sorted(r.returncode==0 for r in results),[False,True]);saved=ok(call(self.root,'check'))
        dest=self.root/'second-copy';dest.mkdir();shutil.copy2(self.file,dest/'map.md');self.assertEqual(saved,ok(call(dest,'read')));self.assertNotEqual(call(dest,'apply',self.rev,add()).returncode,0)
    def test_tampered_graph_or_changed_anchor(self):
        self.save(add());b=self.file.read_bytes();self.file.write_bytes(b.replace(b'  n0',b'  fake0',1));self.assertNotEqual(b,self.file.read_bytes());self.assertNotEqual(call(self.root,'check').returncode,0)
        self.file.write_bytes(b.replace(b'INBOX["Inbox"]',b'INBOX["Other"]',1));self.assertNotEqual(call(self.root,'check').returncode,0)
    def test_empty_project_and_scoped_paths(self):
        st=ok(call(self.root,'init','missing',path='new.md'));ok(call(self.root,'apply',st['token'],add(links=['@project']),path='new.md'))
        for path in ('../outside.md','uploads/map.md','.env','/tmp/no-map.md'):
            self.assertNotEqual(call(self.root,'init','missing',path=path).returncode,0)
    def test_conflict_markers_and_unrelated_prose(self):
        self.file.write_bytes(b'notes\n'+self.file.read_bytes());self.assertNotEqual(call(self.root,'apply',self.rev,add()).returncode,0)
        fresh=ok(call(self.root,'read'));ok(call(self.root,'apply',fresh['token'],add()));self.assertTrue(self.file.read_bytes().startswith(b'notes\n'))
        self.file.write_bytes(b'<<<<<<< other\n'+self.file.read_bytes());self.assertNotEqual(call(self.root,'check').returncode,0)
if __name__=='__main__':unittest.main(verbosity=2)
