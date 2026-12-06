"""Checks the actual CLI on a temporary local project, never a production repo."""
import hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
CLI=Path(__file__).with_name('atlas.py')

class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name).resolve()/'repo'; self.root.mkdir(); (self.root/'README.md').write_text('test')
    def cli(self,cmd,*args,data=None):
        return subprocess.run([sys.executable,'-I','-B',str(CLI),cmd,'--root',str(self.root),'--project','demo','--map','FEATURES.md',*args],text=True,input=data,capture_output=True,timeout=10)
    def test_read_returns_a_write_token_for_that_map_even_before_init(self):
        def read_token(name):
            cmd=[sys.executable,'-IB',str(CLI),'read','--root',str(self.root),'--project','demo','--map',name]
            r=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stderr);return json.loads(r.stdout)['token']
        left=read_token('FEATURES.md'); right=read_token('ANOTHER.md')
        self.assertNotEqual(left,right,'write tokens must identify the selected map, even when both are absent')
        self.assertNotEqual(self.cli('init','--writer-approved','--expect','missing').returncode,0)
        self.assertEqual(self.cli('init','--writer-approved','--expect',left).returncode,0)

    def test_ledger_workflow_requires_write_intent_and_verifies_revision(self):
        self.assertTrue(CLI.is_file(),'no command exists to coordinate feature & code operations')
        self.assertNotEqual(self.cli('init','--expect','missing').returncode,0); self.assertFalse((self.root/'FEATURES.md').exists())
        fresh=json.loads(self.cli('read').stdout)['token']; r=self.cli('init','--writer-approved','--expect',fresh); self.assertEqual(r.returncode,0,r.stderr); token=json.loads(r.stdout)['token']; self.assertTrue(token)
        rec=json.dumps({'id':'reminder','title':'موعد','links':['@project'],'status':'planned'})
        r=self.cli('apply','--writer-approved','--expect',token,data=rec); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(json.loads(r.stdout)['revision'],1)
        self.assertNotEqual(self.cli('apply','--writer-approved','--expect',token,data=rec).returncode,0)
        original=(self.root/'FEATURES.md').read_bytes(); r=self.cli('read'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(json.loads(r.stdout)['counts']['features'],1); self.assertEqual(original,(self.root/'FEATURES.md').read_bytes())

    def test_unmapped_project_and_map_only_search_do_not_initialize_anything(self):
        r=self.cli('search','--query','booking'); self.assertEqual(r.returncode,0,r.stderr); d=json.loads(r.stdout)
        self.assertFalse(d['map']['initialized']); self.assertFalse(d['graph']['indexed']); self.assertEqual(d['result']['product'],[])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),['README.md'])
        self.assertNotEqual(self.cli('trace','--feature','a').returncode,0)

    def test_unrelated_options_do_not_silently_initialize_a_map(self):
        r=self.cli('init','--expect','missing','--writer-approved','--scope','src'); self.assertNotEqual(r.returncode,0,'read/index and write arguments must not get mixed'); self.assertFalse((self.root/'FEATURES.md').exists())
        self.assertNotEqual(self.cli('index').returncode,0)
    def test_map_in_symlinked_ancestry_is_not_selected_as_a_checkout(self):
        alias=Path(self.tmp.name).resolve()/'link'; alias.symlink_to(self.root,target_is_directory=True); child=self.root/'nested'; child.mkdir()
        r=subprocess.run([sys.executable,'-I','-B',str(CLI),'read','--root',str(alias/'nested'),'--project','demo','--map','MAP.md'],capture_output=True)
        self.assertNotEqual(r.returncode,0,'must not silently switch to a different checkout through an ancestor link')

    def test_sync_of_proposal_returns_verified_product_and_empty_code_without_promotion(self):
        fresh=json.loads(self.cli('read').stdout)['token']; token=json.loads(self.cli('init','--writer-approved','--expect',fresh).stdout)['token']; rec={'id':'pre','title':'Planned','links':['@project'],'status':'planned'}
        r=self.cli('sync','--writer-approved','--expect',token,data=json.dumps(rec)); self.assertEqual(r.returncode,0,r.stderr); d=json.loads(r.stdout); self.assertEqual(d['result']['product']['status'],'planned'); self.assertEqual(d['map']['revision'],1); self.assertFalse(d['graph']['indexed']); self.assertFalse(d['result']['acceptance_proven'])
        (self.root/'work.py').write_text('def work(): pass\n'); before=(self.root/'FEATURES.md').read_bytes(); rec.update(status='source',source='work.py'); r=self.cli('sync','--writer-approved','--expect',d['map']['token'],data=json.dumps(rec)); self.assertNotEqual(r.returncode,0); self.assertEqual(before,(self.root/'FEATURES.md').read_bytes())

    def test_one_install_resolves_a_portable_binding_and_safe_unconfigured_project(self):
        def auto(cmd,*args):return subprocess.run([sys.executable,'-I','-B',str(CLI),cmd,'--root',str(self.root),*args],text=True,capture_output=True,timeout=10)
        r=auto('read'); self.assertEqual(r.returncode,0,r.stderr); d=json.loads(r.stdout); self.assertEqual(d['project'],'repo'); self.assertFalse(d['initialized']); self.assertFalse((self.root/'FEATURES.md').exists())
        self.assertNotEqual(auto('init','--writer-approved','--expect','missing').returncode,0,'init requires an explicit choice of map, not a guessed default')
        (self.root/'feature-atlas.json').write_text(json.dumps({'version':1,'project':'other-id','map':'CUSTOM.md'})); fresh=json.loads(auto('read').stdout)['token']; r=auto('init','--writer-approved','--expect',fresh); self.assertEqual(r.returncode,0,r.stderr); self.assertTrue((self.root/'CUSTOM.md').is_file()); self.assertEqual(json.loads(r.stdout)['project'],'other-id')
        self.assertNotEqual(auto('read','--project','wrong').returncode,0); self.assertFalse((self.root/'FEATURES.md').exists())

    def test_explicit_root_never_changes_the_callers_working_directory(self):
        import atlas,argparse
        launch=Path.cwd(); a=argparse.Namespace(cmd='read',root=str(self.root),map='FEATURES.md',project='demo',expect=None,writer_approved=False,mermaid=False,file=None,scope=[],query=None,feature=None,limit=12)
        try:
            self.assertFalse(atlas.run(a)['initialized']); self.assertEqual(Path.cwd(),launch,'a library read changed its caller working directory')
        finally: os.chdir(launch)
        with self.assertRaisesRegex(ValueError,'root|directory'): atlas.run(argparse.Namespace(**{**vars(a),'root':''}))

    def test_manifest_has_one_meaning_and_a_bounded_size(self):
        p=self.root/'feature-atlas.json'
        p.write_text('{"version":1,"project":"demo","map":"NOT_THE_MAP.md","map":"FEATURES.md"}')
        self.assertNotEqual(self.cli('read').returncode,0,'a binding must not have two values for one field')
        p.write_text(json.dumps({'version':1,'project':'demo','map':'FEATURES.md'})+' '*4096)
        self.assertNotEqual(self.cli('read').returncode,0)
        p.write_text(json.dumps({'version':1,'project':'demo','map':'FEATURES.md'}));self.assertEqual(self.cli('read').returncode,0)

    def test_broken_binding_does_not_silently_use_a_default_map(self):
        (self.root/'feature-atlas.json').write_text(json.dumps({'version':1,'map':'','project':''})); r=subprocess.run([sys.executable,'-I','-B',str(CLI),'read','--root',str(self.root)],capture_output=True); self.assertNotEqual(r.returncode,0)

if __name__=='__main__':unittest.main()
