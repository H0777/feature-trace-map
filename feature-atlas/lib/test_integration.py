"""End-to-end integration against the real installed engines. No network or existing repos."""
import json,os,statistics,subprocess,sys,tempfile,time,unittest
from pathlib import Path
CLI=[str(Path(__file__).resolve().parents[1]/'bin'/'feature-atlas')]

class Integrated(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.temp=Path(t.name).resolve(); self.env=dict(os.environ,HOME=str(self.temp/'user'),TMPDIR=str(self.temp)); (self.temp/'user').mkdir(mode=0o700)
        self.a=self.temp/'one'/'identical'; self.b=self.temp/'two'/'identical'
        for p,word in ((self.a,'book_visit'),(self.b,'other_site')):
            (p/'src').mkdir(parents=True); (p/'README.md').write_text('synthetic'); (p/'src/visits.py').write_text('def send_notice():\n    return True\n\ndef '+word+'():\n    return send_notice()\n')
    def run_cli(self,p,cmd,*args,data=None,want_ok=True):
        r=subprocess.run([*CLI,cmd,'--root',str(p),'--project','demo','--map','MAP.md',*args],text=True,input=None if data is None else json.dumps(data),env=self.env,capture_output=True,timeout=90)
        if not want_ok:
            self.assertNotEqual(r.returncode, 0)
            return {}
        self.assertEqual(r.returncode,0,r.stderr[:850]); return json.loads(r.stdout)
    def add(self,p,token,id,status,links,source=None):
        rec=dict(id=id,title=id,links=links,status=status)
        if source:rec['source']=source
        return self.run_cli(p,'apply','--expect',token,'--writer-approved',data=rec)['token']
    def test_actual_engines_trace_impact_safety_project_isolation_and_invalidation(self):
        scope=['--scope','src']; a=self.a; b=self.b
        new=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved'); t=self.add(a,new['token'],'visit','source',['@project'],'src/visits.py'); self.add(a,t,'reminder','planned',['visit'])
        cold=self.run_cli(a,'trace','--feature','visit','--mermaid',*scope); self.assertEqual(cold['graph']['cache'],'miss'); self.assertIn('book_visit',str(cold['result']['evidence']['symbols'])); self.assertIn('recorded file',cold['result']['mermaid']); self.assertGreater(cold['result']['code_relation_count'],0)
        initial_map=(a/'MAP.md').read_bytes(); self.assertEqual(self.run_cli(a,'impact','--file','src/visits.py',*scope)['result']['direct_features'],['visit'])
        planned=self.run_cli(a,'trace','--feature','reminder',*scope); self.assertEqual(planned['graph']['cache'],'hit'); self.assertFalse(planned['result']['acceptance_proven']); self.assertEqual(planned['result']['evidence']['symbol_count'],0); self.assertEqual(initial_map,(a/'MAP.md').read_bytes())
        other=self.run_cli(b,'search','--query','book_visit',*scope); self.assertEqual(other['graph']['cache'],'miss'); self.assertEqual(other['result']['code'],[]); self.assertFalse(other['map']['initialized']); self.assertFalse((b/'MAP.md').exists()); self.assertTrue(self.run_cli(b,'search','--query','other_site',*scope)['result']['code'])
        f=a/'src/visits.py'; st=f.stat(); f.write_text(f.read_text().replace('book_visit','edit_visit')); os.utime(f,ns=(st.st_atime_ns,st.st_mtime_ns)); change=self.run_cli(a,'search','--query','edit_visit',*scope); self.assertEqual(change['graph']['cache'],'miss'); self.assertNotEqual(change['graph']['fingerprint'],cold['graph']['fingerprint']); self.assertTrue(change['result']['code']); self.assertEqual(initial_map,(a/'MAP.md').read_bytes())

    def test_cli_indexes_approved_fixture_code_but_excludes_data_directories(self):
        p=self.a; (p/'src/feature.py').write_text('def approved_symbol():\n    return True\n')
        for subdir in ('uploads','backups','credentials'):
            d=p/'src'/subdir;d.mkdir();(d/'toy.py').write_text('def excluded_synthetic_symbol(): pass\n')
        included=self.run_cli(p,'search','--scope','src','--query','approved_symbol');self.assertTrue(included['result']['code'])
        self.assertEqual(included['graph']['files'],2)
        excluded=self.run_cli(p,'search','--scope','src','--query','excluded_synthetic_symbol');self.assertEqual(excluded['result']['code'],[])
        for subdir in ('uploads','backups','credentials'):
            self.run_cli(p,'index','--scope','src/'+subdir,want_ok=False)
        self.assertFalse((p/'MAP.md').exists())

    def test_identical_map_bytes_do_not_make_two_checkouts_the_same_write_target(self):
        for p in (self.a,self.b):
            fresh=self.run_cli(p,'read')['token']; self.run_cli(p,'init','--writer-approved','--expect',fresh)
        a,b=[self.run_cli(p,'check') for p in (self.a,self.b)]
        self.assertEqual(a['map_digest'],b['map_digest']); self.assertNotEqual(a['token'],b['token']); self.assertNotEqual(a['checkout_id'],b['checkout_id'])

    def test_invalid_trace_or_search_is_rejected_before_code_indexing(self):
        results=[]
        for cmd,args in [('trace',['--feature','unrecorded']),('search',['--query','x'*161])]:
            r=subprocess.run([*CLI,cmd,'--root',str(self.a),'--scope','src',*args],text=True,env=self.env,capture_output=True,timeout=30)
            self.assertNotEqual(r.returncode,0);results.append(r.stderr)
        self.assertEqual(list((self.temp/'user').rglob('index.json')),[],'invalid lookups should not build a cache')
        self.assertIn('unknown feature',results[0]);self.assertIn('160',results[1])

    def test_sync_validates_selected_graph_before_the_product_write(self):
        a=self.a; original=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved'); before=(a/'MAP.md').read_bytes()
        (a/'unselected.py').write_text('def omitted(): pass\n'); record={'id':'visit','title':'زيارة','status':'source','source':'unselected.py','links':['@project']}
        self.run_cli(a,'sync','--writer-approved','--expect',original['token'],'--scope','src',data=record,want_ok=False); self.assertEqual(before,(a/'MAP.md').read_bytes())
        record['source']='src/visits.py'; r=self.run_cli(a,'sync','--writer-approved','--expect',original['token'],'--scope','src','--mermaid',data=record); self.assertEqual(r['map']['revision'],1); self.assertEqual(r['result']['evidence']['binding'],'recorded_file'); self.assertIn('recorded file',r['result']['mermaid']); self.assertFalse(r['result']['acceptance_proven'])

    def test_real_source_edit_at_the_write_boundary_is_not_reported_as_stable_evidence(self):
        # Only schedule a normal fixture edit. The graph, fingerprint, and map writer are real.
        import argparse, io
        from unittest.mock import patch
        import atlas, ledger_access
        for point,p in [('before',self.a),('after',self.b)]:
            with self.subTest(point=point):
                original=self.run_cli(p,'init','--expect',self.run_cli(p,'read')['token'],'--writer-approved')
                saved=(p/'MAP.md').read_bytes(); file=p/'src/visits.py'
                row={'id':'visit','title':'زيارة','links':['@project'],'status':'source','source':'src/visits.py'}
                opts=argparse.Namespace(root=str(p),project='demo',map='MAP.md',cmd='sync',expect=original['token'],writer_approved=True,scope=['src'],mermaid=False,file=None,feature=None,query=None,limit=12)
                real=ledger_access.operate; events=[]
                def edit():
                    file.write_text('def edited_visit():\n    return True\n'); events.append(point)
                def around(root,project,path,cmd,**options):
                    if cmd=='apply' and point=='before': edit()
                    model=real(root,project,path,cmd,**options)
                    if cmd=='apply' and point=='after': edit()
                    return model
                with patch.dict(os.environ,{'HOME':self.env['HOME'],'TMPDIR':self.env['TMPDIR']}),patch.object(ledger_access,'operate',around),io.TextIOWrapper(io.BytesIO(json.dumps(row).encode())) as stdin,patch.object(sys,'stdin',stdin):
                    if point=='before':
                        with self.assertRaisesRegex(ValueError,'source fingerprint changed'): atlas.run(opts)
                    else:
                        result=atlas.run(opts)
                self.assertEqual(events,[point]); check=self.run_cli(p,'check')
                if point=='before':
                    self.assertEqual((p/'MAP.md').read_bytes(),saved);self.assertEqual(check['revision'],0)
                else:
                    self.assertEqual(check['revision'],1);self.assertEqual(result['map']['token'],check['token'])
                    self.assertEqual(result['graph'],{'indexed':False,'reason':'scope_changed_after_write'})
                    self.assertEqual(result['result']['evidence']['binding'],'scope_changed_after_write')
                    self.assertEqual(result['result']['evidence']['symbols'],[]);self.assertEqual(result['result']['code_relations'],[])
                    self.assertFalse(result['result']['acceptance_proven']);self.assertTrue(any('do not repeat' in w for w in result['warnings']))
                    fresh=self.run_cli(p,'trace','--feature','visit','--scope','src');self.assertEqual(fresh['map']['revision'],1)
                    self.assertEqual(fresh['graph']['cache'],'miss');self.assertTrue(any('edited_visit' in n['label'] for n in fresh['result']['evidence']['symbols']))

    def test_post_write_identity_error_returns_only_the_verified_map(self):
        import argparse
        from unittest.mock import patch
        import atlas, atlas_cache, ledger_access

        p = self.a
        selected = p.stat()
        original = self.run_cli(p, 'init', '--expect', self.run_cli(p, 'read')['token'], '--writer-approved')
        row = dict(id='visit', title='Visit', links=['@project'], status='source', source='src/visits.py')
        opts = argparse.Namespace(root=str(p), project='demo', map='MAP.md', cmd='sync', expect=original['token'],
                                  writer_approved=True, scope=['src'], mermaid=True, file=None, feature=None, query=None, limit=12)
        fingerprint = atlas_cache.current_fingerprint

        def post_write_check(root, scopes, engine_id, supported, *, expected_root_stat=None):
            # Bytes remain available; only the requested identity check reports an error.
            if expected_root_stat is None:
                return fingerprint(root, scopes, engine_id, supported)
            self.assertTrue(os.path.samestat(expected_root_stat, selected))
            raise ValueError('checkout directory changed')

        with patch.dict(os.environ, self.env), patch.object(atlas, 'read_record', return_value=row), \
             patch.object(ledger_access, 'operate', wraps=ledger_access.operate) as ledger, \
             patch.object(atlas_cache, 'current_fingerprint', side_effect=post_write_check) as recheck:
            output = atlas.run(opts)
        recheck.assert_called_once()
        self.assertEqual(sum(call.args[3] == 'apply' for call in ledger.call_args_list), 1)
        self.assertEqual(output['map'], self.run_cli(p, 'check'))
        self.assertEqual(output['map']['revision'], 1)
        self.assertEqual(output['graph'], {'indexed': False, 'reason': 'scope_changed_after_write'})
        result = output['result']
        self.assertEqual(result['product']['id'], row['id'])
        self.assertEqual(result['evidence'], dict(binding='scope_changed_after_write', file=row['source'], symbol_count=0, symbols=[]))
        self.assertEqual((result['code_relations'], result['code_relation_count']), ([], 0))
        self.assertNotIn('indexed symbol', result['mermaid'])
        self.assertFalse(result['acceptance_proven'])
        self.assertIn('Run trace again; do not repeat the write.', ' '.join(output['warnings']))

    def test_written_source_spelling_remains_readable_in_both_directions(self):
        p=self.a; fresh=self.run_cli(p,'read'); initialized=self.run_cli(p,'init','--writer-approved','--expect',fresh['token'])
        row=dict(id='visit',title='زيارة',links=['@project'],status='source',source='./src//visits.py')
        s=self.run_cli(p,'sync','--writer-approved','--expect',initialized['token'],'--scope','src',data=row)
        self.assertEqual(s['result']['product']['source'],row['source']); self.assertEqual(s['result']['evidence']['file'],'src/visits.py')
        self.assertEqual(s['result']['evidence']['binding'],'recorded_file'); self.assertEqual(s['graph']['fingerprint'],self.run_cli(p,'index','--scope','src')['graph']['fingerprint'])
        self.assertEqual(self.run_cli(p,'impact','--scope','src','--file','./src/visits.py')['result']['direct_features'],['visit'])
        self.assertEqual(self.run_cli(p,'trace','--feature','visit')['result']['evidence']['binding'],'graph_not_requested')

    def test_real_cross_file_trace_and_reverse_feature_impact(self):
        a=self.a
        for name,code in {'notify.py':'def send_notice():\n    return True\n','visits.py':'from notify import send_notice\n\ndef book_visit():\n    return send_notice()\n','decoy.py':'def send_notice():\n    return False\n'}.items():
            (a/name).write_text(code)
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        for fid,status,links,source in (('booking','source',['@project'],'visits.py'),('delivery','source',['@project'],'notify.py'),('unrelated','source',['@project'],'decoy.py'),('future','planned',['booking'],'decoy.py')):
            token=self.add(a,token,fid,status,links,source)
        before=(a/'MAP.md').read_bytes(); scope=('--scope','notify.py','--scope','visits.py','--scope','decoy.py')
        t=self.run_cli(a,'trace','--feature','booking',*scope)['result']
        calls={(e['source']['file'],e['target']['file'],e['confidence']) for e in t['code_relations'] if e['relation']=='calls'}
        self.assertEqual(calls,{('visits.py','notify.py','EXTRACTED')})
        reverse=self.run_cli(a,'impact','--file','notify.py',*scope)['result']; self.assertEqual(reverse['direct_features'],['delivery']); self.assertEqual(reverse['one_hop_features'],['booking']); self.assertEqual(reverse['product_dependents'],['future']); self.assertFalse(reverse['acceptance_proven']); self.assertEqual(before,(a/'MAP.md').read_bytes())

    def test_dart_limit_disclosure_survives_a_real_cold_and_warm_lookup(self):
        (self.a/'src/view.dart').write_text('class Base {}\nclass View extends Base {}\n'); results=[self.run_cli(self.a,'index','--scope','src/view.dart') for _ in range(2)]
        self.assertEqual([r['graph']['cache'] for r in results],['miss','hit']); self.assertTrue(any('not a Dart AST' in w for w in results[0]['warnings']), 'structural extractor warning missing on cold path'); self.assertEqual(results[0]['warnings'],results[1]['warnings'])

    def test_committed_diff_and_exact_symbol_bindings_are_separate_evidence(self):
        a=self.a
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        self.add(a,token,'visit','source',['@project'],'src/visits.py')
        (a/'anchors.json').write_text(json.dumps({'version':1,'bindings':[
            {'feature':'visit','file':'src/visits.py','label':'book_visit()','kind':'callable','line':4}]}))
        before=(a/'MAP.md').read_bytes()
        trace=self.run_cli(a,'trace','--feature','visit','--scope','src','--bindings','anchors.json')['result']
        self.assertEqual(trace['evidence']['binding'],'recorded_symbol')
        self.assertEqual(trace['evidence']['symbol_count'],1)
        exact=self.run_cli(a,'impact','--file','src/visits.py','--symbol','book_visit()','--line','4',
                           '--scope','src','--bindings','anchors.json')['result']
        self.assertEqual(exact['direct_features'],['visit'])
        self.assertEqual(exact['symbol']['line'],4)
        def git(*argv):
            return subprocess.run(['git','-C',str(a),*argv],check=True,capture_output=True,text=True).stdout.strip()
        git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid')
        git('add','.');git('commit','-qm','base');base=git('rev-parse','HEAD')
        (a/'src/visits.py').write_text((a/'src/visits.py').read_text().replace('return send_notice()', 'return bool(send_notice())'))
        git('add','src/visits.py');git('commit','-qm','changed')
        diff=self.run_cli(a,'impact','--diff',base+'..HEAD','--scope','src')['result']
        self.assertEqual(diff['changed_file_count'],1)
        self.assertEqual(diff['entries'][0]['impact']['direct_features'],['visit'])
        self.assertEqual(diff['entries'][0]['change']['status'],'modified')
        self.assertFalse(diff['entries'][0]['impact']['acceptance_proven'])
        self.assertEqual(before,(a/'MAP.md').read_bytes())
        (a/'src/visits.py').write_text('def uncommitted(): pass\n')
        self.run_cli(a,'impact','--diff',base+'..HEAD','--scope','src',want_ok=False)

    def test_explicit_test_report_is_bound_to_scope_but_never_acceptance_proof(self):
        a=self.a
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        self.add(a,token,'visit','source',['@project'],'src/visits.py')
        indexed=self.run_cli(a,'index','--scope','src')
        report={'version':1,'scope_fingerprint':indexed['graph']['fingerprint'],
                'checkout_id':indexed['map']['checkout_id'],
                'runs':[{'feature':'visit','test':'test_visit','status':'passed','file':'src/test_visits.py'},
                        {'feature':'visit','test':'test_warning','status':'skipped','file':'src/test_visits.py'}]}
        (a/'results.json').write_text(json.dumps(report))
        source_before=(a/'src/visits.py').read_bytes(); map_before=(a/'MAP.md').read_bytes()
        output=self.run_cli(a,'trace','--feature','visit','--scope','src','--test-results','results.json')
        self.assertEqual(output['test_evidence']['provenance'],'imported_report_unverified')
        self.assertEqual(output['test_evidence']['counts'],{'passed':1,'failed':0,'skipped':1})
        self.assertFalse(output['result']['acceptance_proven'])
        self.assertEqual((a/'MAP.md').read_bytes(),map_before)
        self.assertEqual((a/'src/visits.py').read_bytes(),source_before)
        html=subprocess.run([*CLI,'trace','--root',str(a),'--project','demo','--map','MAP.md',
                             '--feature','visit','--scope','src',
                             '--test-results','results.json','--format','html'],env=self.env,capture_output=True,text=True,timeout=90)
        self.assertEqual(html.returncode,0,html.stderr)
        self.assertIn('imported_report_unverified',html.stdout)
        self.assertIn('acceptance_not_proven',html.stdout)
        self.assertNotIn('<script',html.stdout)
        report['scope_fingerprint']='0'*64
        (a/'results.json').write_text(json.dumps(report))
        self.run_cli(a,'trace','--feature','visit','--scope','src','--test-results','results.json',want_ok=False)

    def test_hidden_later_feature_keeps_its_reported_failure_after_limit(self):
        a=self.a
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        for i in range(13):
            token=self.add(a,token,f'visit-{i:02}','source',['@project'],'src/visits.py')
        indexed=self.run_cli(a,'index','--scope','src')
        report={'version':1,'scope_fingerprint':indexed['graph']['fingerprint'],
                'checkout_id':indexed['map']['checkout_id'],
                'runs':[{'feature':'visit-12','test':'late_failure','status':'failed','file':'src/test_visits.py'}]}
        (a/'results.json').write_text(json.dumps(report))
        result=self.run_cli(a,'impact','--file','src/visits.py','--scope','src',
                            '--limit','2','--test-results','results.json')
        self.assertEqual(result['result']['counts']['direct'],13)
        self.assertEqual(len(result['result']['direct_features']),2)
        self.assertEqual(result['test_evidence']['counts']['failed'],1)
        self.assertEqual(result['test_evidence']['other_feature_run_count'],0)
        self.assertIn('visit-12',result['test_evidence']['features'])
        self.assertFalse(result['result']['acceptance_proven'])

    def test_unbound_symbol_candidate_keeps_its_reported_failure(self):
        a=self.a
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        self.add(a,token,'visit','source',['@project'],'src/visits.py')
        indexed=self.run_cli(a,'index','--scope','src')
        (a/'results.json').write_text(json.dumps({
            'version':1,'scope_fingerprint':indexed['graph']['fingerprint'],
            'checkout_id':indexed['map']['checkout_id'],
            'runs':[{'feature':'visit','test':'test_visit','status':'failed','file':'src/test_visits.py'}]}))
        output=self.run_cli(a,'impact','--file','src/visits.py','--symbol','book_visit()',
                            '--line','4','--scope','src','--test-results','results.json')
        self.assertEqual(output['result']['direct_features'],[])
        self.assertEqual(output['result']['unbound_file_features'],['visit'])
        self.assertEqual(output['test_evidence']['counts']['failed'],1)
        self.assertEqual(output['test_evidence']['other_feature_run_count'],0)
        self.assertIn('visit',output['test_evidence']['features'])
        self.assertFalse(output['result']['acceptance_proven'])

    def test_omitted_diff_file_does_not_hide_its_failed_test(self):
        a=self.a
        (a/'src/notices.py').write_text('def notify():\n    return True\n')
        token=self.run_cli(a,'init','--expect',self.run_cli(a,'read')['token'],'--writer-approved')['token']
        token=self.add(a,token,'notice','source',['@project'],'src/notices.py')
        self.add(a,token,'visit','source',['@project'],'src/visits.py')
        def git(*argv):
            return subprocess.run(['git','-C',str(a),*argv],check=True,capture_output=True,text=True).stdout.strip()
        git('init','-q'); git('config','user.name','Fixture'); git('config','user.email','fixture@example.invalid')
        git('add','.'); git('commit','-qm','base'); base=git('rev-parse','HEAD')
        (a/'src/notices.py').write_text('def notify():\n    return False\n')
        (a/'src/visits.py').write_text((a/'src/visits.py').read_text().replace('return send_notice()', 'return bool(send_notice())'))
        git('add','src'); git('commit','-qm','change both')
        indexed=self.run_cli(a,'index','--scope','src')
        (a/'results.json').write_text(json.dumps({
            'version':1,'scope_fingerprint':indexed['graph']['fingerprint'],
            'checkout_id':indexed['map']['checkout_id'],
            'runs':[{'feature':'visit','test':'test_visit','status':'failed','file':'src/test_visits.py'}]}))
        output=self.run_cli(a,'impact','--diff',base+'..HEAD','--scope','src',
                            '--limit','1','--test-results','results.json')
        self.assertEqual(output['result']['changed_file_count'],2)
        self.assertEqual(output['result']['omitted_file_count'],1)
        self.assertEqual(output['result']['entries'][0]['change']['path'],'src/notices.py')
        self.assertEqual(output['test_evidence']['counts']['failed'],1)
        self.assertEqual(output['test_evidence']['other_feature_run_count'],0)
        self.assertIn('visit',output['test_evidence']['features'])

    def test_measure_selected_scope_cold_and_warm_end_to_end(self):
        a=self.a
        for n in range(100):
            (a/'src'/f'module_{n}.py').write_text('\n'.join(f'def action_{n}_{k}():\n    return {k}' for k in range(8))+'\n')
        times=[]; caches=[]
        for i in range(4):
            start=time.perf_counter(); out=self.run_cli(a,'search','--query','action_0_','--scope','src','--limit','3'); times.append(round((time.perf_counter()-start)*1000,2)); caches.append(out['graph']['cache'])
            self.assertTrue(out['result']['code']); self.assertLessEqual(len(out['result']['code']),3)
        self.assertEqual(caches,['miss','hit','hit','hit']); print('BENCH '+json.dumps({'files':out['graph']['files'],'nodes':out['graph']['nodes'],'edges':out['graph']['edges'],'cold_ms':times[0],'warm_samples_ms':times[1:],'median_warm_ms':statistics.median(times[1:])}))

    def test_one_file_edit_rebuild_matches_an_independent_clean_graph(self):
        import atlas_cache,graph_backend
        a=self.a
        (a/'src/notices.py').write_text('def send_notice():\n    return True\n')
        (a/'src/visits.py').write_text('from notices import send_notice\n\ndef book_visit():\n    return send_notice()\n')
        for i in range(24):
            (a/'src'/f'module_{i}.py').write_text(f'def action_{i}():\n    return {i}\n')
        def index(cache):
            return atlas_cache.get_index(a,'bench',['src'],cache,graph_backend.ENGINE_ID,
                                         set(graph_backend.SUPPORTED),graph_backend.extract,bound=True)
        original,initial=index(self.temp/'cache-one')
        self.assertEqual(initial['rebuild_strategy'],'full_scope')
        self.assertEqual(index(self.temp/'cache-one')[1]['rebuild_strategy'],'verified_cache_reuse')
        (a/'src/notices.py').write_text('def send_notice():\n    return False\n')
        start=time.perf_counter(); edited,change=index(self.temp/'cache-one'); edit_ms=(time.perf_counter()-start)*1000
        start=time.perf_counter(); clean,fresh=index(self.temp/'cache-two'); full_ms=(time.perf_counter()-start)*1000
        self.assertEqual((change['cache'],fresh['cache']),('miss','miss'))
        self.assertEqual(change['rebuild_strategy'],'full_scope')
        self.assertEqual(change['fingerprint'],fresh['fingerprint'])
        self.assertNotEqual(change['fingerprint'],initial['fingerprint'])
        self.assertEqual(edited,clean,'an edit result must match an independent full build exactly')
        print('BENCH_EDIT '+json.dumps({'files':change['files'],'strategy':change['rebuild_strategy'],
                                      'one_edit_full_rebuild_ms':round(edit_ms,2),
                                      'independent_full_rebuild_ms':round(full_ms,2),
                                      'samples':1,'speedup_claim':False}))

if __name__=='__main__':unittest.main(verbosity=2)
