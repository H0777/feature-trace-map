"""Two independent evidence layers joined by exact relative source path only."""
from collections import defaultdict
from pathlib import PurePosixPath
import re
import unicodedata


def source_key(value):
    """Local POSIX join key. Preserve the ledger's verbatim path in its history."""
    if not isinstance(value,str) or not value.strip() or len(value)>512 or any(
        ch in '\\:`<>"' or unicodedata.category(ch).startswith('C') for ch in value
    ):
        raise ValueError('expected a nonempty relative source file path')
    path=PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(
        p.startswith('.') or p.lower() in ('secrets','uploads','credentials') or
        p.lower().endswith(('.db','.sqlite','.sqlite3','.pem','.key')) for p in path.parts
    ):
        raise ValueError('invalid or protected source file path')
    return path.as_posix()


def search_key(text):
    if not isinstance(text,str) or not 1<=len(text.strip())<=160:
        raise ValueError('search requires 1..160 characters')
    return text.strip().casefold()


def symbol(node):
    return {k:node[k] for k in ('id','label','file','line','kind') if k in node}


class Query:
    def __init__(self, ledger, graph=None, bindings=None):
        stamp=ledger.get('checkout_id')
        if not isinstance(stamp,str) or not re.fullmatch(r'[0-9a-f]{64}',stamp):
            raise ValueError('unidentified ledger checkout; read the selected map again')
        self.indexed=graph is not None
        if self.indexed:
            if not isinstance(graph,dict) or graph.get('checkout_id')!=stamp:
                raise ValueError('graph and ledger checkout identities differ; reindex the selected checkout')
        else:
            graph={'nodes':[],'edges':[]}
        self.map=ledger
        self.records=ledger['features']
        self.sources={k:source_key(r['source']) for k,r in self.records.items() if 'source' in r}
        self.bindings=bindings or {}
        for fid, spec in self.bindings.items():
            if (fid not in self.records or self.records[fid]['status']!='source'
                    or not isinstance(spec,dict) or set(spec)!={'feature','file','label','kind','line'}
                    or spec['feature']!=fid or source_key(spec['file'])!=self.sources.get(fid)):
                raise ValueError('symbol binding feature or file disagrees with the product record')
        self.nodes={}; self.files=defaultdict(list); self.incident=defaultdict(list)
        for n in graph['nodes']:
            nid=n['id']
            if nid in self.nodes: raise ValueError('ambiguous upstream node ID')
            self.nodes[nid]=symbol(n); self.files[n['file']].append(nid)
        self.edges=[]
        for e in graph['edges']:
            a,b=e['source'],e['target']
            if a not in self.nodes or b not in self.nodes: raise ValueError('unresolved graph endpoint')
            i=len(self.edges); self.edges.append((a,b,e['relation'],e.get('confidence','UNKNOWN')))
            self.incident[a].append(i)
            if b!=a: self.incident[b].append(i)
        for ids in self.files.values(): ids.sort()

    def _binding_ids(self, fid):
        spec=self.bindings[fid]
        return [nid for nid in self.files.get(spec['file'],()) if all(
            self.nodes[nid].get(key)==spec[key] for key in ('label','kind','line'))]

    def _relations(self, ids, limit):
        positions=sorted({i for nid in ids for i in self.incident[nid]})
        results=[]
        for i in positions[:limit]:
            a,b,rel,confidence=self.edges[i]
            results.append({'source':self.nodes[a],'target':self.nodes[b],'relation':rel,'confidence':confidence})
        return results,len(positions)

    def feature(self, fid, limit=12):
        if not 1<=limit<=100: raise ValueError('limit must be 1..100')
        row=self.records.get(fid)
        if row is None and fid in self.map['anchors']: row={'id':fid,'title':self.map['anchors'][fid],'status':'baseline','links':[]}
        if row is None: raise ValueError('unknown feature ID; search the product map first')
        incoming=sorted(self.map['incoming'].get(fid,())); product={**row,'links':row['links'][:limit],'link_count':len(row['links']),'incoming':incoming[:limit],'incoming_count':len(incoming)}
        path=self.sources.get(fid); ids=self.files.get(path,()) if path and row['status']=='source' else ()
        if not path: state='no_recorded_file'
        elif row['status']=='planned': state='planned_reference_only'
        elif not self.indexed: state='graph_not_requested'
        elif fid in self.bindings:
            selected=self._binding_ids(fid)
            ids=selected if len(selected)==1 else ()
            state='recorded_symbol' if ids else 'symbol_not_found_in_scope'
        else: state='recorded_file' if ids else 'no_symbols_in_scope'
        rel,n=self._relations(ids,limit)
        evidence={'binding':state,'file':path,'symbol_count':len(ids),'symbols':[self.nodes[i] for i in ids[:limit]]}
        if fid in self.bindings:
            evidence['requested_symbol']={key:self.bindings[fid][key] for key in ('label','kind','line')}
        return {'product':product,'evidence':evidence,'code_relations':rel,'code_relation_count':n,'acceptance_proven':False}

    def impact(self, path, limit=12, *, symbol_label=None, symbol_line=None, include_related=False):
        if not 1<=limit<=100: raise ValueError('limit must be 1..100')
        path=source_key(path)
        symbol_mode=symbol_label is not None
        if symbol_mode:
            if not self.indexed or not isinstance(symbol_label,str) or not symbol_label:
                raise ValueError('symbol impact requires an indexed exact symbol')
            ids=[nid for nid in self.files.get(path,()) if self.nodes[nid]['label']==symbol_label
                 and self.nodes[nid].get('kind')!='file'
                 and (symbol_line is None or self.nodes[nid].get('line')==symbol_line)]
            if len(ids)!=1: raise ValueError('symbol impact requires one exact, unambiguous symbol')
        else:
            if symbol_line is not None: raise ValueError('symbol line requires a symbol label')
            ids=list(self.files.get(path,()))
        positions={i for nid in ids for i in self.incident[nid]}
        neighbors={self.nodes[n]['file'] for i in positions for n in self.edges[i][:2]}
        if not symbol_mode: neighbors.discard(path)
        direct=sorted(fid for fid,p in self.sources.items() if p==path and self.records[fid]['status']=='source'
                      and (not symbol_mode or (fid in self.bindings and self._binding_ids(fid)==ids)))
        planned=sorted(fid for fid,p in self.sources.items() if p==path and self.records[fid]['status']=='planned')
        opposite={n for i in positions for n in self.edges[i][:2] if n not in ids}
        one=sorted(fid for fid,p in self.sources.items() if p in neighbors and self.records[fid]['status']=='source'
                   and (not symbol_mode or (fid in self.bindings and len(self._binding_ids(fid))==1
                                            and self._binding_ids(fid)[0] in opposite)))
        incoming=sorted({f for k in direct+one for f in self.map['incoming'].get(k,())}-set(direct+one))
        rel,n=self._relations(ids,limit)
        result={'file':path,'in_index':bool(ids),'direct_features':direct[:limit],'planned_file_references':planned[:limit],'one_hop_features':one[:limit],'product_dependents':incoming[:limit],'counts':{'direct':len(direct),'planned_file_references':len(planned),'one_hop':len(one),'product_incoming':len(incoming)},'code_relations':rel,'code_relation_count':n,'acceptance_proven':False}
        unbound_file=[]
        unbound_neighbor=[]
        if symbol_mode:
            result['symbol']=self.nodes[ids[0]]
            unbound_file=sorted(fid for fid,p in self.sources.items() if p==path
                                and self.records[fid]['status']=='source' and fid not in self.bindings)
            unbound_neighbor=sorted(fid for fid,p in self.sources.items() if p in neighbors
                                    and p!=path and self.records[fid]['status']=='source'
                                    and fid not in self.bindings)
            result['unbound_file_features']=unbound_file[:limit]
            result['unbound_neighbor_features']=unbound_neighbor[:limit]
            result['counts']['unbound_file']=len(unbound_file)
            result['counts']['unbound_neighbor']=len(unbound_neighbor)
        if include_related:
            # Preserve candidate uncertainty in the visible impact; report joins
            # must include all its candidates, not just exact symbol bindings.
            related=set(direct+planned+one+incoming)
            if symbol_mode:
                related.update(unbound_file+unbound_neighbor)
            result['_related_feature_ids']=sorted(related)
        return result

    def search(self, text, limit=12):
        needle=search_key(text)
        if not 1<=limit<=100: raise ValueError('limit must be 1..100')
        features=[{k:r[k] for k in ('id','title','status')} for _,r in sorted(self.records.items()) if any(needle in str(v).casefold() for v in (r['title'],r['id']))]
        code=[self.nodes[k] for k in sorted(self.nodes) if any(needle in str(v).casefold() for v in (self.nodes[k]['label'],self.nodes[k]['file']))]
        anchors=[{'id':i,'title':t,'status':'baseline'} for i,t in sorted(self.map['anchors'].items()) if needle in i.casefold() or needle in t.casefold()]
        return {'product':features[:limit],'anchors':anchors[:limit],'code':code[:limit],'matches':{'product':len(features),'anchors':len(anchors),'code':len(code)}}


def diagram(trace):
    from living_map import mermaid_text
    lines=['flowchart LR']; names={}
    def node(key,label):
        if key not in names:
            names[key]='n'+str(len(names)); lines.append(f'  {names[key]}["{mermaid_text(str(label)[:200])}"]')
        return names[key]
    def edge(a,b,kind,dotted=False):
        # relation labels are data, never Mermaid directives
        lines.append('  '+a+(' -.->|' if dotted else ' -->|')+mermaid_text(kind[:90])+'| '+b)
    p=trace['product']; prod=node(('product',p['id']),p['title']+' / '+p['status'])
    for peer in p['links']: edge(prod,node(('product',peer),peer),'product link')
    for peer in p['incoming']: edge(node(('product',peer),peer),prod,'product link')
    f=trace['evidence']['file']
    if f:
        file_node=node(('file',f),f); edge(prod,file_node,'planned reference' if p['status']=='planned' else 'recorded file',True)
        for s in trace['evidence']['symbols']: edge(file_node,node(('code',s['id']),s['label']),'indexed symbol',True)
    for e in trace['code_relations']:
        a,b=e['source'],e['target']; edge(node(('code',a['id']),a['label']),node(('code',b['id']),b['label']),e['relation']+' / '+str(e['confidence']))
    return '\n'.join(lines)
