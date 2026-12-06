"""Portable living Markdown feature map, v1. Python 3.9+. Run from project root."""
import argparse
from contextlib import contextmanager
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata

START='<!-- living-feature-map:v1 BEGIN -->'
END='<!-- living-feature-map:v1 END -->'
ID=r'[A-Za-z][A-Za-z0-9_.-]{0,79}'

def need(condition,message):
    if not condition: raise ValueError(message)

def scoped(value):
    need(isinstance(value,str) and value and '\\' not in value and ':' not in value,'expected relative project path')
    need(len(value)<=512 and all(not unicodedata.category(c).startswith('C') and c not in '`<>"' for c in value),'invalid path characters')
    p=Path(value)
    need(not p.is_absolute() and p.parts and all(not c.startswith('.') and c.lower() not in ('uploads','secrets','credentials') and not c.lower().endswith(('.db','.sqlite','.sqlite3','.pem','.key')) for c in p.parts),'invalid or protected path')
    absolute=Path.cwd()/p
    need(absolute.resolve()==absolute,'symlinks are not supported')
    return absolute

def raw(p):
    if not p.exists():return None
    need(p.is_file() and p.stat().st_size < 16*1024*1024,'map is not a regular bounded file')
    return p.read_bytes()

def digest(b):return hashlib.sha256(b).hexdigest() if b is not None else 'missing'

def split(text):
    need(not re.search(r'^(?:<<<<<<< |=======\s*$|>>>>>>> )', text, re.M),'unresolved merge conflict; reconcile first')
    if START not in text and END not in text:return text,None,''
    need(text.count(START)==text.count(END)==1 and text.index(START)<text.index(END),'invalid managed block')
    pre,rest=text.split(START);middle,post=rest.split(END)
    return pre,START+middle+END,post

def baseline(text):
    hits={}
    for block in re.findall(r'^```mermaid[^\S\n]*\n(.*?)^```',text,re.M|re.S):
        for k,v in re.findall(r'^\s*([A-Za-z][\w.-]*)\["([^"\n]+)"\](?:::\:\w+)?\s*;?\s*$',block,re.M):
            hits.setdefault('@'+k,[]).append(v)
    return {k:re.sub(r'<br\s*/?>',' / ',v[0]) for k,v in hits.items() if len(v)==1 and k!='@project'}

def clean_title(s):
    return isinstance(s,str) and 1<=len(s)<=160 and s==s.strip() and all(not unicodedata.category(c).startswith('C') for c in s) and not any(x in s for x in ('<','>','`'))

def validate(row,store,anchors,live=True):
    need(isinstance(row,dict) and set(row) in ({'id','title','links','status'},{'id','title','links','status','source'}),'invalid fields: provide id, title, links, status and optional source')
    k=row['id']; need(isinstance(k,str) and re.fullmatch(ID,k),'invalid feature id');need(clean_title(row['title']),'invalid title')
    ls=row['links'];need(isinstance(ls,list) and ls and all(isinstance(x,str) for x in ls) and len(ls)==len(set(ls)),'expected unique non-empty links')
    for x in ls: need(x!=k and (x in anchors or x in store),'unknown or self target: '+x)
    need(row['status'] in ('planned','source'),'invalid status');need(row['status']!='source' or 'source' in row,'source status requires evidence path')
    if 'source' in row:
        path=scoped(row['source']);need(not live or path.is_file(),'missing evidence file: '+row['source'])
    return dict(row,links=sorted(ls))

def replay(doc,anchors):
    need(isinstance(doc,dict) and set(doc)=={'schema','project','history'} and doc['schema']==1 and isinstance(doc['history'],list),'unknown map schema')
    store={}; bound={}
    for index,event in enumerate(doc['history'],1):
        need(isinstance(event,dict) and set(event)=={'rev','utc','record','anchors'} and event['rev']==index and isinstance(event['utc'],str),'invalid history')
        row=event['record'];snap=event['anchors'];need(isinstance(snap,dict) and isinstance(row,dict) and isinstance(row.get('links'),list),'invalid history record')
        need(set(snap)=={x for x in row['links'] if isinstance(x,str) and x.startswith('@')} and all(isinstance(v,str) for v in snap.values()),'anchor snapshot mismatch')
        normalized=validate(row,store,snap,False);need(normalized==row,'noncanonical link order')
        store[row['id']]=row;bound[row['id']]=snap
    for k,row in store.items():
        validate(row,store,anchors);need(all(anchors.get(a)==label for a,label in bound[k].items()),'referenced anchor changed for '+k+'; review baseline identity')
    return store

def mermaid_text(text):
    # Mermaid entity encoding for syntax-bearing characters inside quoted labels.
    return ''.join(c if (c.isalnum() or c in ' ._-/·،') else '#'+str(ord(c))+';' for c in text)

def block(doc,store,anchors):
    links=sorted((u,v) for u,row in store.items() for v in row['links']);ids=sorted(set(store)|{v for _,v in links});names={k:'n'+str(i) for i,k in enumerate(ids)}
    lines=[START,'','### Feature links · '+doc['project'],'']
    if ids:
        lines+=['```mermaid','flowchart LR']
        for k in ids:
            title=anchors[k] if k.startswith('@') else store[k]['title'];state='' if k.startswith('@') else ' / '+store[k]['status']
            lines.append(f'  {names[k]}["{mermaid_text(k+" · "+title+state)}"]')
        lines += [f'  {names[u]} --> {names[v]}' for u,v in links]+['```','']
    else:lines+=['No feature changes recorded yet.','']
    lines+=['<details><summary>Feature history · JSON</summary>','','```json',json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=2),'```','','</details>','',END]
    return '\n'.join(lines)

def inspect(b,project):
    text=b.decode('utf-8') if b is not None else ''; pre,old,post=split(text); anchors=baseline((pre+post).replace('\r\n','\n'));anchors['@project']=project
    doc={'schema':1,'project':project,'history':[]};store={}
    if old is not None:
        old=old.replace('\r\n','\n');hit=re.search(r'\n```json\n(.*?)\n```\n',old,re.S);need(hit,'missing feature history');doc=json.loads(hit[1]);need(isinstance(doc,dict) and doc.get('project')==project,'project mismatch');store=replay(doc,anchors);need(old==block(doc,store,anchors),'generated map drift; reconcile instead of overwriting')
    return pre,old,post,anchors,doc,store

@contextmanager
def guard(path):
    lock=path.with_name(path.name+'.living-map.lock');fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,'w') as f:f.write(str(os.getpid()))
        yield
    finally:lock.unlink()

def run(args):
    need(re.fullmatch(ID,args.project),'invalid project id');path=scoped(args.map);need(path.suffix.lower()=='.md','map must be Markdown');write=args.cmd in ('init','apply');need(not write or args.expect,'read first; --expect required')
    from contextlib import nullcontext
    with guard(path) if write else nullcontext():
        before=raw(path);v=digest(before);need(not write or args.expect==v,'stale map: read again');pre,old,post,a,doc,store=inspect(before,args.project)
        if args.cmd in ('check','apply'):need(old is not None,'map not initialized')
        change=args.cmd=='init' and old is None
        if args.cmd=='apply':
            payload=sys.stdin.buffer.read(16385);need(len(payload)<=16384,'record too large');row=validate(json.loads(payload.decode('utf-8')),store,a);k=row['id'];change=store.get(k)!=row
            if change:
                event={'rev':len(doc['history'])+1,'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'record':row,'anchors':{x:a[x] for x in row['links'] if x.startswith('@')}};doc['history'].append(event);store=replay(doc,a)
        if change:
            newline='\r\n' if before and b'\r\n' in before else '\n'
            if old is None:
                if before is None:pre='# Feature map · '+args.project
                pre+=newline*2;post=newline
            data=(pre+block(doc,store,a).replace('\n',newline)+post).encode('utf-8');need(len(data)<16*1024*1024,'map size limit');inspect(data,args.project)
            with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.living-map-',delete=False) as f:
                tmp=Path(f.name)
            try:
                with tmp.open('wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
                if before is not None:os.chmod(tmp,stat.S_IMODE(path.stat().st_mode))
                need(raw(path)==before,'map changed during write');os.replace(tmp,path)
            finally:
                if tmp.exists():tmp.unlink()
            need(raw(path)==data,'readback failed');v=digest(data)
        incoming={}
        for k,row in store.items():
            for x in row['links']:incoming.setdefault(x,[]).append(k)
        return {'project':args.project,'initialized':old is not None or change,'token':v,'revision':len(doc['history']),'features':store,'incoming':incoming,'anchors':a}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('cmd',choices=['read','init','apply','check']);p.add_argument('--map',required=True);p.add_argument('--project',required=True);p.add_argument('--expect');args=p.parse_args()
    try:sys.stdout.buffer.write((json.dumps(run(args),ensure_ascii=False,sort_keys=True)+'\n').encode('utf-8'))
    except (ValueError,OSError,KeyError,TypeError) as e:p.exit(1,'map: '+str(e)+'\n')
