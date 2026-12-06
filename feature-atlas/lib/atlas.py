"""Feature Atlas: explicit checkout, separate product intent and structural evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Any, cast

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # trusted installed siblings; never the project root
import bridge
import git_changes
import graph_backend as backend
import living_map
from atlas_cache import _directory  # pinned, component-wise, no-follow directory open


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def read_manifest(root_fd):
    """Use the same handle for the metadata check and the bounded read."""
    name = 'feature-atlas.json'
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 4096:
            raise ValueError('project binding must be one regular file of at most 4096 bytes')
        data = stream.read(4097)
        after = os.fstat(fd)
        live = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
        signature = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if len(data) != before.st_size or len(data) > 4096 or signature(before) != signature(after) or signature(after) != signature(live):
            raise ValueError('project binding changed during read; select the checkout again')
    obj = json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
    if not isinstance(obj, dict) or set(obj) != {'version', 'project', 'map'} or type(obj['version']) is not int or obj['version'] != 1:
        raise ValueError('invalid project binding schema')
    if not isinstance(obj['project'], str) or not re.fullmatch(living_map.ID, obj['project']) or not isinstance(obj['map'], str) or not obj['map'].strip():
        raise ValueError('invalid project binding values')
    return obj


def target(a, root, root_fd):
    project, map_path = a.project, a.map
    obj = read_manifest(root_fd)
    if obj is not None:
        if (project is not None and project != obj['project']) or (map_path is not None and map_path != obj['map']):
            raise ValueError('arguments disagree with the project binding')
        project, map_path = obj['project'], obj['map']
    if a.cmd in ('init','apply','sync') and not (project and map_path):
        raise ValueError('map writes require explicit --project and --map, or a project-approved binding')
    if map_path is not None and not project:
        raise ValueError('supply the exact --project with a map')
    if project is None:
        project = root.name if re.fullmatch(living_map.ID, root.name) else 'project-'+hashlib.sha256(os.fsencode(root)).hexdigest()[:16]
    if not re.fullmatch(living_map.ID, project):
        raise ValueError('invalid project id')
    map_path = bridge.source_key('docs/feature-map.md' if map_path is None else map_path)
    if not map_path.lower().endswith('.md'):
        raise ValueError('map must be Markdown')
    return project, map_path


def summary(model):
    return {key:model[key] for key in ('project','revision','initialized','token','map_digest','checkout_id')} | {
        'counts':{'features':len(model['features']), 'anchors':len(model['anchors'])}}


def read_record():
    data = sys.stdin.buffer.read(16385)
    if len(data) > 16384:
        raise ValueError('record too large')
    row = json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
    if not isinstance(row, dict) or set(row) not in ({'id','title','links','status'}, {'id','title','links','status','source'}):
        raise ValueError('invalid record fields')
    if row['status'] not in ('planned','source') or (row['status']=='source' and 'source' not in row):
        raise ValueError('invalid status or missing source path')
    if 'source' in row:
        bridge.source_key(row['source'])
    return row


def validate_options(a):
    diff = getattr(a, 'diff', None)
    bindings = getattr(a, 'bindings', None)
    label = getattr(a, 'symbol', None)
    line = getattr(a, 'line', None)
    tests = getattr(a, 'test_results', None)
    output_format = getattr(a, 'format', 'json')
    for present, allowed, name in ((a.scope, ('index','impact','search','trace','sync'), '--scope'),
                                  (a.mermaid, ('trace','sync'), '--mermaid'), (a.feature is not None, ('trace',), '--feature'),
                                  (a.query is not None, ('search',), '--query'), (a.file is not None, ('impact',), '--file'),
                                  (diff is not None, ('impact',), '--diff'), (bindings is not None, ('trace','impact'), '--bindings'),
                                  (label is not None, ('impact',), '--symbol'), (line is not None, ('impact',), '--line'),
                                  (tests is not None, ('trace','impact'), '--test-results'),
                                  (output_format == 'html', ('trace','impact'), '--format html')):
        if present and a.cmd not in allowed:
            raise ValueError(name+' does not apply to this command')
    if a.cmd == 'impact' and (a.file is None) == (diff is None):
        raise ValueError('impact requires exactly one of --file or --diff BASE..HEAD')
    if label is not None and (a.file is None or diff is not None or not label or len(label) > 180):
        raise ValueError('--symbol requires --file and a bounded exact symbol label')
    if line is not None and (label is None or not 1 <= line <= 1_000_000_000):
        raise ValueError('--line requires --symbol and a valid source line')
    if bindings is not None and not a.scope:
        raise ValueError('--bindings requires an approved source scope')
    if tests is not None and not a.scope:
        raise ValueError('--test-results requires an approved source scope')
    if a.cmd in ('init','apply','sync'):
        if not a.writer_approved or not a.expect:
            raise ValueError('writer approval and --expect TOKEN from a fresh read of this map are required')
    elif a.writer_approved or a.expect is not None:
        raise ValueError('write options are not valid on read-only commands')
    if not 1 <= a.limit <= 100:
        raise ValueError('limit must be 1..100')
    if a.cmd in ('index','impact') and not a.scope:
        raise ValueError('provide an approved --scope for this code query')
    if a.cmd == 'trace' and not a.feature:
        raise ValueError('trace requires --feature ID')
    if a.cmd == 'search':
        bridge.search_key(a.query)


def run(a):
    if not isinstance(a.root, (str, Path)) or not str(a.root).strip():
        raise ValueError('provide a nonempty project root directory')
    raw = Path(a.root).expanduser()
    root = raw.absolute(); home = Path.home().resolve()
    if '..' in raw.parts or root != root.resolve(strict=True) or root == home or root in home.parents or root == root.parent:
        raise ValueError('choose a specific nonsymlinked project root, not HOME or its ancestors')
    validate_options(a)
    impact_file = bridge.source_key(a.file) if a.cmd == 'impact' and a.file is not None else None
    if impact_file and (root / impact_file).resolve() != root / impact_file:
        raise ValueError('linked impact file is not a project file')
    from ledger_access import operate
    with _directory(root) as root_fd:
        st = os.fstat(root_fd)
        project, map_path = target(a, root, root_fd)
        expected = hashlib.sha256(json.dumps([str(root),project,int(st.st_dev),int(st.st_ino)],ensure_ascii=False,separators=(',',':')).encode('utf-8')).hexdigest()

        def ledger(cmd, **kw):
            if cmd in ('init','apply') and target(a,root,root_fd) != (project,map_path):
                raise ValueError('project binding changed; read and reconcile before writing')
            m = operate(root, project, map_path, cmd, **kw)
            if m.get('checkout_id') != expected:
                raise ValueError('checkout changed during the request; read the project again')
            return m

        if a.cmd in ('read','check'):
            return summary(ledger(a.cmd))
        if a.cmd in ('apply','init'):
            row = read_record() if a.cmd=='apply' else None
            return summary(ledger(a.cmd, expect=a.expect, record=row))
        if a.cmd == 'sync':
            m = ledger('check')
            if m['token'] != a.expect:
                raise ValueError('map or selected target changed; read and reconcile before retrying')
            row = read_record()
            if row['status']=='source' and not a.scope:
                raise ValueError('source sync requires an explicit scope containing the evidence file')
        elif a.cmd == 'trace':
            m = ledger('read')
            if a.feature not in m['features'] and a.feature not in m['anchors']:
                raise ValueError('unknown feature ID; search the product map first')
        else:
            m = None
        graph = None; meta = {'indexed':False}; warnings = []
        change_set = None
        related_all: set[str] = set()
        if a.scope:
            from atlas_cache import get_index
            if getattr(a, 'diff', None) is not None:
                change_set = git_changes.changes(root, a.diff, a.scope, backend.SUPPORTED)
            graph, info = get_index(root,project,a.scope,Path.home()/'.cache/feature-atlas/v1',backend.ENGINE_ID,set(backend.SUPPORTED),backend.extract,bound=True)
            meta = dict(info,indexed=True,engine=backend.ENGINE_ID,nodes=len(graph['nodes']),edges=len(graph['edges']))
            warnings = list(graph.get('warnings',[]))[:8]
            if change_set is not None:
                git_changes.verify_checkout(root, change_set['head'], a.scope, backend.SUPPORTED)
        if m is None or (a.scope and a.cmd != 'sync'):
            m = ledger('read')
        bindings = None
        if getattr(a, 'bindings', None) is not None:
            import symbol_bindings
            bindings = symbol_bindings.load(root_fd, a.bindings)
        q = bridge.Query(m,graph,bindings)
        if a.cmd == 'sync':
            snapshot = None
            if row['status']=='source':
                if not q.files.get(bridge.source_key(row['source'])):
                    raise ValueError('source file has no indexed nodes in the selected scope; map not changed')
                snapshot = dict(scopes=list(a.scope),engine_id=backend.ENGINE_ID,extensions=sorted(backend.SUPPORTED),fingerprint=meta['fingerprint'])
            m = ledger('apply',expect=a.expect,record=row,snapshot=snapshot)
            # Code and Markdown have no joint filesystem transaction. Never present stale code
            # if it changes just after a successful product write, or invite a blind retry.
            if snapshot is not None:
                from atlas_cache import current_fingerprint
                try:
                    fresh = (current_fingerprint(root, a.scope, backend.ENGINE_ID, backend.SUPPORTED,
                                                 expected_root_stat=st) == snapshot['fingerprint'])
                except (OSError,ValueError,RuntimeError):
                    fresh = False
                if not fresh:
                    graph = None; meta = {'indexed':False,'reason':'scope_changed_after_write'}
                    warnings = ['Map write was verified; the checkout or source scope could not be verified afterward. Run trace again; do not repeat the write.']
            q = bridge.Query(m,graph)
        if a.cmd in ('trace','sync'):
            result = q.feature(row['id'] if a.cmd=='sync' else a.feature, a.limit)
            if meta.get('reason')=='scope_changed_after_write':
                result['evidence']['binding']='scope_changed_after_write'
            if a.mermaid:
                result['mermaid'] = bridge.diagram(result)
        elif a.cmd=='impact':
            include_related = getattr(a, 'test_results', None) is not None
            if change_set is None:
                result = q.impact(impact_file,a.limit,symbol_label=getattr(a,'symbol',None),
                                  symbol_line=getattr(a,'line',None),include_related=include_related)
            else:
                displayed = change_set['files'][:a.limit]
                entries=[]
                related_all=set()
                # Display limits cannot silently drop a failure associated with
                # another changed file; only the visible entries are serialized.
                for item in change_set['files'] if include_related else displayed:
                    impact=q.impact(item['path'],a.limit,include_related=include_related)
                    if include_related:
                        related_all.update(impact.pop('_related_feature_ids'))
                    if len(entries)<len(displayed):
                        entries.append({'change':item,'impact':impact})
                result = {'selection':change_set['selection'], 'base':change_set['base'], 'head':change_set['head'],
                          'changed_file_count':len(change_set['files']), 'excluded_changed_path_count':change_set['excluded_count'],
                          'omitted_file_count':len(change_set['files'])-len(displayed),
                          'scope_limited':True, 'uncommitted_changes_included':False,
                          'entries':entries,
                          'analysis':'possible impact from current indexed graph and product map; not historical execution',
                          'acceptance_proven':False}
                warnings.append('Committed diff paths are joined to the current graph only; deleted or renamed history may lack code edges.')
        elif a.cmd=='search':
            result = q.search(a.query,a.limit)
        else:
            result = {'extensions':sorted(backend.SUPPORTED)}
        result_map = cast(dict[str, Any], result)
        document = {'map':summary(m),'graph':meta,'result':result_map,'warnings':warnings}
        if getattr(a, 'test_results', None) is not None:
            import test_evidence
            report = test_evidence.load(root_fd, a.test_results, fingerprint=meta['fingerprint'],
                                        checkout_id=m['checkout_id'])
            if set(report['features']) - set(m['features']):
                raise ValueError('test report names a feature absent from this map')
            if a.cmd == 'trace':
                related = {a.feature}
            elif change_set is None:
                related = set(result_map.pop('_related_feature_ids'))
            else:
                related = related_all
            selected = {fid:report['features'].get(fid,[]) for fid in sorted(related) if fid in m['features']}
            counts = {status:sum(row['status']==status for rows in selected.values() for row in rows)
                      for status in ('passed','failed','skipped')}
            other_count = sum(len(rows) for fid,rows in report['features'].items() if fid not in related)
            document['test_evidence'] = {'provenance':'imported_report_unverified',
                                         'scope_fingerprint':report['scope_fingerprint'],
                                         'checkout_id':report['checkout_id'],
                                         'features':selected,'counts':counts,'other_feature_run_count':other_count,
                                         'report_is_partial_or_unverified':True, 'acceptance_proven':False}
            from atlas_cache import current_fingerprint
            if current_fingerprint(root,a.scope,backend.ENGINE_ID,set(backend.SUPPORTED),
                                   expected_root_stat=st)!=meta['fingerprint']:
                raise ValueError('selected source changed while importing a test report')
            if change_set is not None:
                git_changes.verify_checkout(root, change_set['head'], a.scope, backend.SUPPORTED)
            warnings.append('Imported test results are unverified claims, not proof that Atlas ran the tests or accepted the feature.')
        elif change_set is not None:
            # Check again after the query; verification cannot make an actively
            # mutating worktree atomic, but must not knowingly return stale code.
            git_changes.verify_checkout(root, change_set['head'], a.scope, backend.SUPPORTED)
        return document


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cmd',choices=('read','check','init','apply','index','trace','impact','search','sync'))
    p.add_argument('--root',required=True); p.add_argument('--project'); p.add_argument('--map')
    p.add_argument('--expect',help='token from a fresh read of the same checkout and map'); p.add_argument('--writer-approved',action='store_true')
    p.add_argument('--scope',action='append',default=[],help='approved source file or directory; repeatable')
    p.add_argument('--feature'); p.add_argument('--file'); p.add_argument('--diff'); p.add_argument('--bindings')
    p.add_argument('--symbol'); p.add_argument('--line',type=int); p.add_argument('--test-results'); p.add_argument('--format',choices=('json','html'),default='json')
    p.add_argument('--query'); p.add_argument('--limit',type=int,default=12); p.add_argument('--mermaid',action='store_true'); a=p.parse_args()
    try:
        document=run(a)
        if a.format=='html':
            from report_view import render_html
            print(render_html(document))
        else:
            print(json.dumps(document,ensure_ascii=False,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,ImportError,subprocess.SubprocessError) as exc:
        p.exit(1,'feature-atlas: '+str(exc)+'\n')

if __name__=='__main__': main()
