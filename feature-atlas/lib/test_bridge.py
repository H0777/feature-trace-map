"""Synthetic public-contract tests. Never read user applications."""
import unittest
import bridge


def ledger():
    return {'project':'demo','checkout_id':'a'*64,'revision':3,'initialized':True,'anchors':{'@project':'demo'},'features':{
        'booking':{'id':'booking','title':'حجز موعد','status':'source','source':'app/booking.py','links':['@project']},
        'reminder':{'id':'reminder','title':'تنبيه موعد','status':'planned','links':['booking']},
        'elsewhere':{'id':'elsewhere','title':'Other','status':'source','source':'other/booking.py','links':['@project']}},'incoming':{'booking':['reminder'],'@project':['booking','elsewhere']}}


def graph():
    return {'checkout_id':'a'*64,'nodes':[{'id':'a','file':'app/booking.py','line':2,'label':'book'}, {'id':'b','file':'app/notify.py','line':4,'label':'notify'}, {'id':'c','file':'other/booking.py','line':9,'label':'book'}], 'edges':[{'source':'a','target':'b','relation':'calls','confidence':'EXTRACTED'}]}


class BridgeTests(unittest.TestCase):
    def test_checked_out_graph_and_ledger_must_share_the_producer_identity(self):
        m,g=ledger(),graph(); m['checkout_id']='a'*64; g['checkout_id']='b'*64
        with self.assertRaisesRegex(ValueError,'checkout'): bridge.Query(m,g)
        g['checkout_id']=m['checkout_id']; self.assertEqual(bridge.Query(m,g).feature('booking')['evidence']['binding'],'recorded_file')
        for key in ('map','graph'):
            with self.subTest(key=key):
                a,b=dict(m),dict(g); (a if key=='map' else b).pop('checkout_id')
                with self.assertRaisesRegex(ValueError,'checkout'): bridge.Query(a,b)

    def test_feature_trace_is_exact_path_join_with_two_distinct_provenances(self):
        self.assertIsNotNone(bridge,'the cross-map query module is missing')
        r=bridge.Query(ledger(),graph()).feature('booking')
        self.assertEqual(r['product']['links'],['@project']); self.assertEqual(r['product']['incoming'],['reminder'])
        self.assertEqual([v['id'] for v in r['evidence']['symbols']],['a']); self.assertEqual(r['evidence']['binding'],'recorded_file')
        self.assertEqual(r['code_relations'][0]['target']['file'],'app/notify.py'); self.assertEqual(r['code_relations'][0]['confidence'],'EXTRACTED')
        self.assertFalse(r['acceptance_proven'])

    def test_reverse_file_impact_separates_direct_from_neighbor_and_planned_links(self):
        q=bridge.Query(ledger(),graph()); self.assertTrue(hasattr(q,'impact'),'no reverse impact query yet')
        r=q.impact('app/notify.py'); self.assertEqual(r['direct_features'],[])
        self.assertEqual(r['one_hop_features'],['booking']); self.assertNotIn('elsewhere',r['one_hop_features'])
        self.assertEqual(r['product_dependents'],['reminder']); self.assertFalse(r['acceptance_proven'])
        self.assertEqual(q.feature('reminder')['evidence']['binding'],'no_recorded_file')
        self.assertEqual(q.feature('reminder')['code_relations'],[])

    def test_search_keeps_feature_and_code_namespaces_and_limits_returns(self):
        q=bridge.Query(ledger(),graph()); self.assertTrue(hasattr(q,'search'),'no typed lookup yet')
        self.assertEqual([x['id'] for x in q.search('موعد',1)['product']],['booking'])
        self.assertEqual(q.search('موعد',1)['matches']['product'],2)
        self.assertEqual([x['file'] for x in q.search('notify',1)['code']],['app/notify.py'])
        with self.assertRaises(ValueError): q.search(' ',2)

    def test_diagram_has_distinct_edges_and_does_not_render_input_markup(self):
        self.assertTrue(hasattr(bridge,'diagram'),'no two-layer diagram yet')
        m=ledger(); m['features']['booking']['title']='قرار [test]'; g=graph(); g['nodes'][0]['label']='book"] ; click a'
        r=bridge.Query(m,g).feature('booking'); out=bridge.diagram(r)
        self.assertIn('recorded file',out); self.assertIn('product link',out); self.assertIn('calls',out); self.assertIn('تن',str(m)); self.assertNotIn('book"] ; click',out)

    def test_relative_spellings_join_without_changing_recorded_product_history(self):
        m=ledger();m['features']['booking']['source']='./app//booking.py'
        q=bridge.Query(m,graph()); trace=q.feature('booking')
        self.assertEqual(trace['product']['source'],'./app//booking.py')
        self.assertEqual(trace['evidence']['binding'],'recorded_file')
        self.assertEqual(q.impact('./app/booking.py')['direct_features'],['booking'])
        for bad in (None,'','  ','../not-here.py'):
            with self.subTest(bad=bad),self.assertRaises(ValueError):q.impact(bad)

    def test_product_only_trace_does_not_claim_a_completed_symbol_search(self):
        m=ledger();a=bridge.Query(m).feature('booking');b=bridge.Query(m,dict(checkout_id=m['checkout_id'],nodes=[],edges=[])).feature('booking')
        self.assertEqual(a['evidence']['binding'],'graph_not_requested'); self.assertEqual(b['evidence']['binding'],'no_symbols_in_scope')
        self.assertFalse(a['acceptance_proven']); self.assertFalse(b['acceptance_proven'])

    def test_baseline_anchor_is_searchable_without_becoming_an_implementation(self):
        q=bridge.Query(ledger(),graph()); res=q.search('@project'); self.assertIn('anchors',res,'missing baseline anchor results')
        self.assertEqual(res['anchors'][0]['id'],'@project'); a=q.feature('@project',1)
        self.assertEqual(a['product']['status'],'baseline'); self.assertEqual(a['evidence']['binding'],'no_recorded_file')
        self.assertEqual(a['product']['incoming'],['booking']); self.assertEqual(a['product']['incoming_count'],2)

    def test_planned_file_reference_is_not_a_verified_implementation_binding(self):
        m=ledger(); m['features']['reminder']['source']='app/booking.py'; q=bridge.Query(m,graph()); t=q.feature('reminder')
        self.assertEqual(t['evidence']['binding'],'planned_reference_only'); self.assertEqual(t['evidence']['symbols'],[]); self.assertEqual(t['code_relations'],[])
        im=q.impact('app/booking.py'); self.assertEqual(im['direct_features'],['booking']); self.assertEqual(im['planned_file_references'],['reminder'])

    def test_explicit_symbol_anchor_never_silently_falls_back_to_the_whole_file(self):
        g=graph();g['nodes'][0]['kind']='callable'
        spec={'feature':'booking','file':'app/booking.py','label':'book','kind':'callable','line':2}
        q=bridge.Query(ledger(),g,{'booking':spec})
        t=q.feature('booking')
        self.assertEqual(t['evidence']['binding'],'recorded_symbol')
        self.assertEqual([n['id'] for n in t['evidence']['symbols']],['a'])
        self.assertEqual([e['relation'] for e in t['code_relations']],['calls'])
        self.assertFalse(t['acceptance_proven'])
        broken=bridge.Query(ledger(),g,{'booking':{**spec,'line':3}}).feature('booking')
        self.assertEqual(broken['evidence']['binding'],'symbol_not_found_in_scope')
        self.assertEqual(broken['evidence']['symbols'],[])
        self.assertEqual(broken['code_relations'],[])
        with self.assertRaisesRegex(ValueError,'file|feature'):
            bridge.Query(ledger(),g,{'booking':{**spec,'file':'app/notify.py'}})

    def test_exact_symbol_impact_distinguishes_bound_and_file_level_uncertainty(self):
        g=graph();g['nodes'][0]['kind']='callable'
        spec={'feature':'booking','file':'app/booking.py','label':'book','kind':'callable','line':2}
        q=bridge.Query(ledger(),g,{'booking':spec})
        hit=q.impact('app/booking.py',symbol_label='book',symbol_line=2)
        self.assertEqual(hit['direct_features'],['booking'])
        self.assertEqual(hit['symbol']['id'],'a')
        other=q.impact('app/notify.py',symbol_label='notify',symbol_line=4)
        self.assertEqual(other['direct_features'],[])
        self.assertIn('booking',other['one_hop_features'])
        no_anchor=bridge.Query(ledger(),g).impact('app/booking.py',symbol_label='book',symbol_line=2)
        self.assertEqual(no_anchor['direct_features'],[])
        self.assertEqual(no_anchor['unbound_file_features'],['booking'])
        for label,line in [('missing',2),('book',99)]:
            with self.assertRaisesRegex(ValueError,'symbol'):
                q.impact('app/booking.py',symbol_label=label,symbol_line=line)

    def test_exact_symbol_impact_keeps_another_bound_symbol_in_the_same_file(self):
        m=ledger();m['features']['local-helper']={'id':'local-helper','title':'Helper','status':'source',
                                                   'source':'app/booking.py','links':['@project']}
        g=graph();g['nodes'][0]['kind']='callable'
        g['nodes'].append({'id':'d','file':'app/booking.py','line':6,'label':'helper','kind':'callable'})
        g['edges'].append({'source':'a','target':'d','relation':'calls','confidence':'EXTRACTED'})
        specs={'booking':{'feature':'booking','file':'app/booking.py','label':'book','kind':'callable','line':2},
               'local-helper':{'feature':'local-helper','file':'app/booking.py','label':'helper','kind':'callable','line':6}}
        result=bridge.Query(m,g,specs).impact('app/booking.py',symbol_label='book',symbol_line=2)
        self.assertEqual(result['direct_features'],['booking'])
        self.assertEqual(result['one_hop_features'],['local-helper'])
        self.assertNotIn('booking',result['one_hop_features'])

    def test_exact_symbol_discloses_truncated_unbound_file_candidates(self):
        m=ledger();m['features']['second']={'id':'second','title':'Second','status':'source',
                                           'source':'app/booking.py','links':['@project']}
        result=bridge.Query(m,graph()).impact('app/booking.py',limit=1,symbol_label='book',symbol_line=2)
        self.assertEqual(len(result['unbound_file_features']),1)
        self.assertEqual(result['counts']['unbound_file'],2)
        self.assertEqual(result['counts']['unbound_neighbor'],0)

if __name__=='__main__': unittest.main()
