"""Rooted access to the unchanged Living Feature Map engine (POSIX).

Only the short-lived isolated worker runs in the checkout. Its import path and
script come from this installation, never from the selected project.

The native lock coordinates writers; it is not an OS access-control boundary.
POSIX name replacement and unlink do not atomically compare an expected inode.
Handles stay pinned and identities are checked directly around publication.
"""
from contextlib import ExitStack, contextmanager
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

_SCRIPT = Path(__file__).resolve()
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_MAP_LIMIT = 16 << 20                # Native format requires strictly less.
_RECORD_LIMIT = 16384                # Same limit as the native JSON input.
_REQUEST_LIMIT = 1 << 20
_CONTROL = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _hash(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _root_path(root):
    _need(isinstance(root,(str,Path)) and str(root).strip(), 'provide a nonempty project root')
    path = Path(root).expanduser()
    absolute = path.resolve(strict=True)
    home = Path.home().resolve()
    _need('..' not in path.parts and path.absolute() == absolute and absolute != absolute.parent
          and absolute != home and absolute not in home.parents, 'choose a specific nonsymlinked project root')
    return absolute


@contextmanager
def _directory(parts, start=None):
    """Walk components individually: O_NOFOLLOW only applies to the final name."""
    fd = os.open('/', _DIR) if start is None else os.dup(start)
    try:
        for part in parts:
            child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _id(root, project, st):
    _need(isinstance(project, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,79}', project),
          'invalid project id')
    return _hash([str(root), project, int(st.st_dev), int(st.st_ino)])


def project_id(root, project) -> str:
    """Identity of this named checkout and project, including the root inode."""
    root = _root_path(root)
    with _directory(root.parts[1:]) as fd:
        return _id(root, project, os.fstat(fd))


def _token(checkout_id, path, digest):
    return 'fa1:' + _hash(['fa1', checkout_id, str(path), digest])


def _snapshot_args(snapshot):
    _need(isinstance(snapshot, dict) and set(snapshot) == {'scopes', 'engine_id', 'extensions', 'fingerprint'},
          'invalid source snapshot fields')
    scopes, ext = snapshot['scopes'], snapshot['extensions']
    _need(isinstance(scopes, (list, tuple)) and scopes and all(isinstance(s, str) and s for s in scopes),
          'invalid source snapshot scopes')
    _need(isinstance(ext, (list, tuple, set, frozenset)) and ext and all(isinstance(e, str) and e for e in ext),
          'invalid source snapshot extensions')
    _need(all(isinstance(snapshot[k], str) and snapshot[k] for k in ('engine_id', 'fingerprint')),
          'invalid source snapshot engine or fingerprint')
    return dict(snapshot, scopes=list(scopes), extensions=sorted(set(ext)))


def operate(root, project, map_path, cmd, *, expect=None, record=None, snapshot=None) -> dict:
    """Return a full, path-bound map model. No caller cwd change or writer timeout."""
    root = _root_path(root)
    with _directory(root.parts[1:]) as fd:
        checkout_id = _id(root, project, os.fstat(fd))
        if snapshot is not None:
            snapshot = _snapshot_args(snapshot)
        data = _json(dict(root=str(root), checkout_id=checkout_id, project=project, map=os.fspath(map_path),
                          cmd=cmd, expect=expect, record=record, snapshot=snapshot))
        _need(len(data) <= _REQUEST_LIMIT, 'ledger request too large')
        # communicate() drains both pipes; Popen's context manager waits, rather
        # than killing a child that might be holding the original native lock.
        with subprocess.Popen([sys.executable, '-IB', str(_SCRIPT)], cwd=root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=cmd in ('init', 'apply')) as worker:
            output, error = worker.communicate(data)
        if worker.returncode:
            raise ValueError(error.decode('utf-8', errors='replace').strip()[:1000] or 'ledger worker failed')
        result = json.loads(output)
        _need(result['checkout_id'] == checkout_id, 'ledger worker returned a different checkout')
        return result


def _regular(st):
    _need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size < _MAP_LIMIT,
          'map must be a bounded regular single-link Markdown file')


def _signature(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _lstat(parent, name):
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None


_ANY = object()


def _same_entry(a, b):
    if a is None or b is None:
        return a is b
    return _signature(a) == _signature(b)


def _read(parent, name, *, expected=_ANY, pin=None):
    """Read bytes and their identity together; never open a known special file."""
    named = _lstat(parent, name)
    if expected is not _ANY:
        _need(_same_entry(named, expected), 'map changed before verification')
    if named is None:
        return None, None
    _regular(named)
    with ExitStack() as local:
        # A writer retains the old inode until publication and readback finish.
        f = (pin if pin is not None else local).enter_context(os.fdopen(os.open(name, _READ, dir_fd=parent), 'rb'))
        st = os.fstat(f.fileno())
        _regular(st)
        _need(_signature(named) == _signature(st), 'map changed before opening')
        data = f.read(st.st_size + 1)
        after = _lstat(parent, name)
        _need(after is not None and _signature(after) == _signature(os.fstat(f.fileno())) == _signature(st)
              and len(data) == st.st_size, 'map changed during read')
    _need(not _CONTROL.search(data), 'map must contain plain UTF-8 Markdown')
    return data, st


def _model(native, raw, project, checkout_id, path):
    _, old, _, anchors, doc, features = native.inspect(raw, project)
    incoming = {}
    for feature, row in features.items():
        for target in row['links']:
            incoming.setdefault(target, []).append(feature)
    digest = native.digest(raw)
    return dict(project=project, initialized=old is not None, features=features, incoming=incoming,
                anchors=anchors, revision=len(doc['history']), checkout_id=checkout_id,
                token=_token(checkout_id, path, digest), map_digest=digest)


def _live_root(root, cwd_stat, parts=(), parent=None):
    with _directory(root.parts[1:]) as live:
        _need(os.path.samestat(cwd_stat, os.fstat(live)), 'checkout directory changed')
        if parent is not None:
            with _directory(parts, live) as current:
                _need(os.path.samestat(os.fstat(parent), os.fstat(current)), 'map parent directory changed')


def _unlink_owned(parent, name, fd, version=None):
    # The fd remains open: an unrelated replacement cannot reuse its inode.
    named = _lstat(parent, name)
    if (named is not None and os.path.samestat(named, os.fstat(fd))
            and (version is None or _same_entry(named, version))):
        os.unlink(name, dir_fd=parent)


@contextmanager
def _exclusive(parent, name, contents=None):
    # In particular: an existing native lock is *never* removed or recovered.
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    version = None
    try:
        if contents is not None:
            version = os.fstat(fd)
            _need(os.write(fd, contents) == len(contents), 'could not record native lock owner')
            version = os.fstat(fd)
        yield fd
    finally:
        try:
            _unlink_owned(parent, name, fd, version)
        finally:
            os.close(fd)


def _candidate(native, before, project, cmd, record):
    pre, old, post, anchors, doc, store = native.inspect(before, project)
    if cmd == 'apply':
        _need(old is not None, 'map not initialized')
        row = native.validate(record, store, anchors)
        if store.get(row['id']) == row:
            return None  # Reapplying an identical record does not append an event.
        doc['history'].append(dict(rev=len(doc['history']) + 1,
                                   utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), record=row,
                                   anchors={link: anchors[link] for link in row['links'] if link.startswith('@')}))
        store = native.replay(doc, anchors)
    elif old is not None:
        return None
    newline = '\r\n' if before and b'\r\n' in before else '\n'
    if old is None:
        if before is None:
            pre = '# Feature map · ' + project
        pre += newline * 2
        post = newline
    data = (pre + native.block(doc, store, anchors).replace('\n', newline) + post).encode('utf-8')
    _need(len(data) < _MAP_LIMIT, 'map size limit')
    native.inspect(data, project)
    return data


def _write(native, request, root, cwd_stat, relative, parent):
    project, checkout_id = request['project'], request['checkout_id']
    name, path = relative.name, root / relative
    lock = name + '.living-map.lock'
    with ExitStack() as stack:
        # Reject a foreign or stale expectation without touching even the lock
        # namespace. Pin the original; recheck its identity *under* the lock.
        before, original = _read(parent, name, pin=stack)
        _need(request['expect'] == _token(checkout_id, path, native.digest(before)), 'stale map: read again')
        _live_root(root, cwd_stat, relative.parts[:-1], parent)
        lock_fd = stack.enter_context(_exclusive(parent, lock, str(os.getpid()).encode('ascii')))
        lock_version = os.fstat(lock_fd)
        _need(_same_entry(_lstat(parent, name), original), 'map changed while acquiring its lock')
        data = _candidate(native, before, project, request['cmd'], request['record'])
        if data is not None:
            temp = '.living-map-' + secrets.token_hex(16)
            staged = stack.enter_context(_exclusive(parent, temp))
            with os.fdopen(staged, 'wb', closefd=False) as f:
                f.write(data)
            if original is not None:
                os.fchmod(staged, stat.S_IMODE(original.st_mode))
            os.fsync(staged)
            staged_version = os.fstat(staged)
            _need(_read(parent, temp, expected=staged_version)[0] == data, 'staging readback failed')
            _need(_read(parent, name, expected=original)[0] == before, 'map changed during write')

        # Do not load or call the cache for ordinary map operations. The caller's
        # index belongs to a prior observation; sample it again under the native
        # lock, after rendering/fsync and just before the final identity checks.
        snapshot = request['snapshot']
        if snapshot is not None:
            from atlas_cache import current_fingerprint
            current = current_fingerprint(root, snapshot['scopes'], snapshot['engine_id'], set(snapshot['extensions']),
                                          expected_root_stat=cwd_stat)
            _need(current == snapshot['fingerprint'], 'source fingerprint changed; map not changed')
        _live_root(root, cwd_stat, relative.parts[:-1], parent)
        _need(_same_entry(_lstat(parent, lock), lock_version), 'native writer lock changed')
        if data is not None:
            _need(_same_entry(_lstat(parent, temp), staged_version), 'staging file changed')
            _need(_same_entry(_lstat(parent, name), original), 'map target changed before publication')
            if original is None:
                # Publish a complete new file with no overwrite, even on POSIX
                # platforms without a no-replace rename operation.
                os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                _unlink_owned(parent, temp, staged)
            else:
                os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
            committed = os.fstat(staged)
        else:
            data, committed = before, original

        verified, observed = _read(parent, name, expected=committed)
        _need(verified == data, 'committed map readback failed')
        result = _model(native, verified, project, checkout_id, path)
        _live_root(root, cwd_stat, relative.parts[:-1], parent)
        _need(_same_entry(_lstat(parent, name), observed) and _same_entry(_lstat(parent, lock), lock_version),
              'map or lock changed before verification finished')
        return result


def _worker(request):
    import living_map as native  # Trusted sibling, only imported inside the worker.
    cmd, project, root = request['cmd'], request['project'], _root_path(request['root'])
    _need(str(root) == request['root'], 'worker requires a canonical checkout path')
    _need(cmd in ('read', 'check', 'init', 'apply'), 'unknown ledger operation')
    writing = cmd in ('init', 'apply')
    if cmd == 'apply':
        _need(isinstance(request['record'], dict), 'apply requires an explicit record object')
        _need(len(_json(request['record'])) <= _RECORD_LIMIT, 'record too large')
    else:
        _need(request['record'] is None, 'record is only valid for apply')
    if request['snapshot'] is not None:
        _need(cmd == 'apply' and request['record'].get('status') == 'source',
              'a source snapshot requires a source record')
        request['snapshot'] = _snapshot_args(request['snapshot'])
    if writing:
        _need(isinstance(request['expect'], str) and re.fullmatch('fa1:[0-9a-f]{64}', request['expect']),
              'read first: --expect requires a bound map token')
    with ExitStack() as stack:
        cwd = os.open('.', _DIR)
        stack.callback(os.close, cwd)
        cwd_stat = os.fstat(cwd)
        checkout_id = _id(root, project, cwd_stat)
        _need(checkout_id == request['checkout_id'], 'worker cwd differs from requested checkout')
        _live_root(root, cwd_stat)
        relative = native.scoped(request['map']).relative_to(Path.cwd())
        _need(relative.suffix.lower() == '.md', 'map must be Markdown')
        try:
            parent = stack.enter_context(_directory(relative.parts[:-1], cwd))
        except FileNotFoundError:
            # A default map location may not even have a parent yet. A read
            # neither creates it nor mistakes a non-directory for a missing map.
            parent = None
        if writing:
            _need(parent is not None, 'map parent directory does not exist')
            _live_root(root, cwd_stat, relative.parts[:-1], parent)
            return _write(native, request, root, cwd_stat, relative, parent)
        raw, observed = _read(parent, relative.name) if parent is not None else (None, None)
        result = _model(native, raw, project, checkout_id, root / relative)
        _need(cmd != 'check' or result['initialized'], 'map not initialized')
        _live_root(root, cwd_stat, relative.parts[:-1], parent)
        if parent is not None:
            _need(_same_entry(_lstat(parent, relative.name), observed), 'map changed during inspection')
        return result


if __name__ == '__main__':
    sys.path.insert(0, str(_SCRIPT.parent))
    try:
        payload = sys.stdin.buffer.read(_REQUEST_LIMIT + 1)
        _need(len(payload) <= _REQUEST_LIMIT, 'ledger request too large')
        sys.stdout.buffer.write(_json(_worker(json.loads(payload))) + b'\n')
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError) as exc:
        sys.exit('map: ' + str(exc))
