"""Import explicitly selected, unverified test reports without running project code."""

from contextlib import ExitStack
import json
import os
from pathlib import PurePosixPath
import re
import stat
import unicodedata


_LIMIT = 128 * 1024
_SOURCE_SUFFIXES = frozenset({'.py', '.dart', '.ts', '.tsx', '.mts', '.cts', '.js', '.jsx',
                              '.mjs', '.cjs', '.go', '.rs', '.swift', '.kt', '.java',
                              '.cs', '.rb', '.php', '.ex', '.exs', '.c', '.cc', '.cpp',
                              '.h', '.hpp', '.m', '.mm', '.scala', '.sh'})
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _signature(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size,
            st.st_mtime_ns, st.st_ctime_ns)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('invalid JSON constant')


def _source_key(value):
    """Use the map's local POSIX join-key rules without importing project modules."""
    if (not isinstance(value, str) or not value.strip() or len(value) > 512
            or any(ch in '\\:`<>"' or unicodedata.category(ch).startswith('C') for ch in value)):
        raise ValueError('invalid relative file path')
    path = PurePosixPath(value)
    if (path.is_absolute() or not path.parts
            or any(part.startswith('.') or part.lower() in ('secrets', 'uploads', 'credentials')
                   or part.lower().endswith(('.db', '.sqlite', '.sqlite3', '.pem', '.key'))
                   for part in path.parts)):
        raise ValueError('invalid relative file path')
    return path.as_posix()


def _sidecar_parts(name):
    if not isinstance(name, str):
        raise ValueError('invalid sidecar path: select a relative JSON file explicitly')
    try:
        canonical = _source_key(name)
    except ValueError as exc:
        raise ValueError('invalid sidecar path: select a relative JSON file explicitly') from exc
    if canonical != name or not name.lower().endswith('.json'):
        raise ValueError('invalid sidecar path: select a relative JSON file explicitly')
    return name.split('/')


def load(root_fd, name, *, fingerprint, checkout_id):
    """Read a selected JSON sidecar under a pinned checkout directory handle.

    Return ``{'provenance': 'imported_report_unverified',
             'scope_fingerprint': ..., 'checkout_id': ...,
             'features': {feature_id: [{'test': ..., 'status': ..., 'file': ...}]}}``.
    Imported results are claims from a report, not verified acceptance evidence.
    """
    if not isinstance(fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', fingerprint):
        raise ValueError('invalid scope fingerprint')
    if not isinstance(checkout_id, str) or not re.fullmatch(r'[0-9a-f]{64}', checkout_id):
        raise ValueError('invalid checkout identity')
    parts = _sidecar_parts(name)
    with ExitStack() as stack:
        parent = os.dup(root_fd)
        stack.callback(os.close, parent)
        ancestors = []
        for part in parts[:-1]:
            child = os.open(part, _DIR, dir_fd=parent)
            stack.callback(os.close, child)
            ancestors.append((parent, part, child))
            parent = child
        leaf = parts[-1]
        named = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(named.st_mode) or named.st_nlink != 1 or named.st_size > _LIMIT:
            raise ValueError('report must be a bounded single-link regular file')
        fd = os.open(leaf, _READ, dir_fd=parent)
        stack.callback(os.close, fd)
        before = os.fstat(fd)
        if _signature(before) != _signature(named):
            raise ValueError('report changed before reading')
        data = os.read(fd, _LIMIT + 1)
        after = os.fstat(fd)
        live = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
        if len(data) != before.st_size or _signature(before) != _signature(after) or _signature(after) != _signature(live):
            raise ValueError('report changed during reading')
        for ancestor, part, pinned in ancestors:
            try:
                current = os.stat(part, dir_fd=ancestor, follow_symlinks=False)
            except OSError as exc:
                raise ValueError('report directory changed during reading') from exc
            if not stat.S_ISDIR(current.st_mode) or not os.path.samestat(current, os.fstat(pinned)):
                raise ValueError('report directory changed during reading')
    try:
        report = json.loads(data.decode('utf-8'), object_pairs_hook=_unique_object,
                            parse_constant=_reject_constant)
    except RecursionError as exc:
        raise ValueError('invalid JSON nesting') from exc
    if (not isinstance(report, dict) or set(report) != {'version', 'scope_fingerprint', 'checkout_id', 'runs'}
            or type(report['version']) is not int or report['version'] != 1):
        raise ValueError('invalid test report schema')
    if report['scope_fingerprint'] != fingerprint or report['checkout_id'] != checkout_id:
        raise ValueError('report scope fingerprint or checkout identity mismatch')
    if not isinstance(report['runs'], list) or len(report['runs']) > 500:
        raise ValueError('report runs must be a list of at most 500')
    grouped = {}
    for run in report['runs']:
        if not isinstance(run, dict) or set(run) != {'feature', 'test', 'status', 'file'}:
            raise ValueError('invalid test run fields')
        fid = run['feature']
        if not isinstance(fid, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,79}', fid):
            raise ValueError('invalid feature ID')
        label = run['test']
        if (not isinstance(label, str) or not 1 <= len(label) <= 160 or label != label.strip()
                or '](' in label or '![' in label
                or any(not ch.isprintable() or ch in '<>`\\|' for ch in label)):
            raise ValueError('invalid test label')
        if run['status'] not in ('passed', 'failed', 'skipped'):
            raise ValueError('invalid test status')
        path = run['file']
        if (not isinstance(path, str) or _source_key(path) != path
                or PurePosixPath(path).suffix.lower() not in _SOURCE_SUFFIXES):
            raise ValueError('invalid test file path: expected local source file')
        grouped.setdefault(fid, []).append({k: run[k] for k in ('test', 'status', 'file')})
    return {'provenance': 'imported_report_unverified',
            'scope_fingerprint': fingerprint, 'checkout_id': checkout_id,
            'features': grouped}
