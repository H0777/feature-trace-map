"""Bounded, read-only Git revision selection for approved source scopes."""
import os
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess

from atlas_cache import _app_source_slot, _approved_selection, _collect, _normalize_scopes, _safe_name

_MAX_OUTPUT = 1 << 20
_MAX_CHANGED = 1000
_REF = re.compile(r'(?:HEAD|[a-fA-F0-9]{7,64}|[A-Za-z0-9][A-Za-z0-9._/-]{0,127})(?:~[1-9][0-9]{0,2})?\Z')
_HASH = re.compile(r'[0-9a-f]{40,64}\Z')


def _git(root, *args):
    # Git must not inherit a foreign worktree, injected config, or a project PATH.
    exe = '/usr/bin/git' if Path('/usr/bin/git').is_file() else shutil.which('git', path='/usr/bin:/bin:/usr/local/bin')
    if not exe:
        raise ValueError('Git is required for committed diff selection')
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1',
               PATH='/usr/bin:/bin:/usr/local/bin')
    try:
        output = subprocess.run([exe, '-C', str(root), '--no-optional-locks',
                                 '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=' + os.devnull,
                                 *args],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                check=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError('could not inspect the selected Git revisions in this checkout') from exc
    if len(output) > _MAX_OUTPUT:
        raise ValueError('Git changed-path output exceeds the safety limit')
    return output


def _ref(root, ref):
    if not _REF.fullmatch(ref) or '..' in ref or ref.endswith(('.', '/')):
        raise ValueError('invalid Git revision; use BASE..HEAD with commit references')
    sha = _git(root, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').strip()
    if not _HASH.fullmatch(sha.decode('ascii')):
        raise ValueError('Git revision is not a commit')
    return sha.decode('ascii')


def _eligible(path, scopes, supported):
    try:
        name = path.decode('utf-8')
        posix = PurePosixPath(name)
        if (not name or len(name) > 4096 or name != posix.as_posix()
                or posix.is_absolute() or not all(_safe_name(part) or _app_source_slot(posix.parts,i)
                                                   for i,part in enumerate(posix.parts))
                or posix.suffix.lower() not in supported):
            return None
        if not any(scope == '.' or name == scope or name.startswith(scope + '/') for scope in scopes):
            return None
        return name
    except UnicodeDecodeError:
        return None


def verify_checkout(root, head, scopes, supported):
    """Compare every selected byte to HEAD blobs, independent of Git's index.

    `git status` is not an adequate check: assume-unchanged can hide edits,
    ignored directories can hide source, and local clean filters may execute.
    Tree metadata and locally hashed approved bytes need none of those paths.
    """
    if _ref(root, 'HEAD') != head:
        raise ValueError('diff HEAD is not the selected checkout HEAD')
    algorithm = _git(root, 'rev-parse', '--show-object-format=storage').strip()
    if algorithm not in (b'sha1', b'sha256'):
        raise ValueError('unsupported Git object format')
    paths = [] if '.' in scopes else scopes
    listing = _git(root, 'ls-tree', '-rz', '--full-tree', head, '--', *paths)
    if not listing.endswith(b'\0') and listing:
        raise ValueError('incomplete Git tree listing')
    committed = {}
    for entry in listing.split(b'\0')[:-1]:
        try:
            header, raw = entry.split(b'\t',1)
            mode, kind, oid = header.split()
        except ValueError as exc:
            raise ValueError('invalid Git tree listing') from exc
        name = _eligible(raw, scopes, supported)
        if name is not None:
            if kind != b'blob' or mode not in (b'100644',b'100755') or not _HASH.fullmatch(oid.decode('ascii')):
                raise ValueError('selected source differs from committed HEAD; commit or narrow the scope')
            committed[name] = oid.decode('ascii')
    with _approved_selection(root, scopes) as (_, root_fd, _, selected_scopes):
        inputs = _collect(root_fd, selected_scopes, supported)
    if set(inputs) != set(committed):
        raise ValueError('selected source differs from committed HEAD; commit or narrow the scope')
    for name, data in inputs.items():
        prefix = b'blob ' + str(len(data)).encode('ascii') + b'\0'
        digest = hashlib.new(algorithm.decode('ascii'),prefix+data).hexdigest()
        if digest != committed[name]:
            raise ValueError('selected source differs from committed HEAD; commit or narrow the scope')


def changes(root, expression, scopes, supported):
    """Return paths from two committed revisions, never working-tree changes.

    Paths outside approved scopes or ineligible for the source index are counted,
    not exposed. A deleted path can still be a product reference, but its former
    code relationships are not recoverable from the current index.
    """
    if not isinstance(expression, str) or expression.count('..') != 1:
        raise ValueError('expected exactly BASE..HEAD')
    left, right = expression.split('..')
    if not left or not right:
        raise ValueError('expected exactly BASE..HEAD')
    root = Path(root).resolve(strict=True)
    normalized = _normalize_scopes(scopes)
    suffixes = frozenset((s if s.startswith('.') else '.' + s).lower() for s in supported)
    try:
        top = _git(root, 'rev-parse', '--show-toplevel').decode('utf-8').strip()
    except UnicodeDecodeError as exc:
        raise ValueError('invalid Git checkout path') from exc
    if Path(top).resolve(strict=True) != root:
        raise ValueError('Git checkout root must equal --root')
    base, head = _ref(root, left), _ref(root, right)
    verify_checkout(root, head, normalized, suffixes)
    data = _git(root, 'diff', '--no-ext-diff', '--no-textconv', '--find-renames',
                '--name-status', '-z', '--diff-filter=ACDMRT', base, head, '--')
    parts = data.split(b'\0')
    if parts[-1] != b'':
        raise ValueError('incomplete Git changed-path response')
    parts.pop()
    selected, excluded = {}, 0
    i = 0
    while i < len(parts):
        status = parts[i].decode('ascii')
        i += 1
        if not re.fullmatch(r'(?:[ACDMT]|R[0-9]{1,3})', status):
            raise ValueError('unsupported Git path status')
        count = 2 if status.startswith('R') else 1
        if len(parts) - i < count:
            raise ValueError('incomplete Git changed-path response')
        for n, raw in enumerate(parts[i:i + count]):
            name = _eligible(raw, normalized, suffixes)
            if name is None:
                excluded += 1
            else:
                kind = ('renamed_from' if n == 0 else 'renamed_to') if count == 2 else {
                    'A': 'added', 'C': 'copied', 'D': 'deleted', 'M': 'modified', 'T': 'type_changed'
                }[status[0]]
                selected[name] = {'path': name, 'status': kind}
                if len(selected) > _MAX_CHANGED:
                    raise ValueError('too many selected changed paths; narrow the source scope')
        i += count
    return {'selection': 'committed_diff', 'expression': expression, 'base': base, 'head': head,
            'files': [selected[name] for name in sorted(selected)], 'excluded_count': excluded,
            'scope_limited': True, 'uncommitted_changes_included': False}
