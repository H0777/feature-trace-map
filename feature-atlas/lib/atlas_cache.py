"""Bounded local source selection and graph cache (POSIX, Python 3.9+).

The synchronous builder is trusted to extract symbols without executing source or
sending it elsewhere. It receives a private read-only copy, not a process sandbox.
Filename and binary exclusions are conservative filters, not a content-level DLP
scanner. Persistent records contain graph JSON and its integrity envelope only.
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import time
import unicodedata
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Callable, Optional


MAX_SCOPES = 64
MAX_DEPTH = 32
MAX_ENTRIES = 20_000
MAX_FILES = 1_000
MAX_FILE_BYTES = 1 << 20
MAX_TOTAL_BYTES = 16 << 20
MAX_CACHE_BYTES = 32 << 20
LOCK_TIMEOUT_SECONDS = 30.0
_NAMESPACE = 'feature-atlas-v2'
# Never persist raw parser diagnostics: upstream notices can contain arbitrary source text.
_PUBLIC_NOTICES = frozenset(("Edges with ambiguous upstream identifiers were omitted.",
    "Dart uses Graphify's regex structural extractor, not a Dart AST; calls and imports can be incomplete.",
    "Graphify did not extract every selected source file.",
    "Graphify reported syntax errors; the structural graph is partial.",
    "Graphify reported a structural extraction warning; some files may have no symbols."))
_ROLE_COMPONENTS = frozenset(('patient','customer','employee','contact','email'))
_APP_NAME = re.compile(r'(?:patient|customer|employee|contact|email)[_-](?:app|portal|dashboard|client|server|web|api|service|ui|mobile)',re.I)
_RAW_FIELDS = frozenset('''
    raw rawsource rawtext rawcode code sourcecode sourcetext sourcebody sourcebytes
    text content contents filecontent filecontents sourcecontent sourcecontents body
    blob bytes snippet snippets excerpt excerpts docstring docstrings sourcelines ast
'''.split())

# The engine can narrow this code-only list, never expand it to data or documents.
CODE_SUFFIXES = frozenset(('.' + ext) for ext in '''
    py pyi pyx js jsx mjs cjs ts tsx mts cts dart go rs java kt kts swift m mm
    h hh hpp hxx c cc cpp cxx cs fs fsi fsx vb scala sc rb php phtml lua r jl
    ex exs erl hrl hs lhs clj cljs cljc lisp el scm racket zig nim cr groovy
    gradle sh bash zsh fish ps1 pl pm tcl gd sol move vue svelte asm s css scss
    sass less html htm sql
'''.split())
_SKIP_NAMES = set('''
    node_modules bower_components vendor vendors third_party third-party thirdparty
    deps dependencies packages_cache pods carthage venv venvs virtualenv env envs
    __pycache__ __pypackages__ wheelhouse
    build builds dist target out output obj bin coverage deriveddata artifacts
    generated gen cmakefiles site-packages dist-packages framework frameworks
    upload uploads uploaded attachments downloads backup backups dumps logs storage
    userdata user-data user_data testdata fixtures datasets secrets credentials keychains
'''.split())
_SENSITIVE_WORDS = set('''
    secret secrets credential credentials creds password passwords passwd passphrase
    key keys keystore keychain token tokens apikey apikeys bearer pem pkcs12 p12
    upload uploads uploaded attachment attachments backup backups dump dumps pii ssn
    passport passports patient patients customer customers email emails contact contacts
    employee employees ssns dob birthdate addresses payroll salary salaries personal
    sensitive biometric biometrics privatekey dotenv keystores
'''.split())
_SENSITIVE_PHRASES = ('id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519', 'serviceaccount',
                      'accesskey', 'apikey', 'privatekey', 'socialsecurity', 'addressbook',
                      'creditcard', 'bankaccount', 'phonenumber', 'dateofbirth', 'userprofile',
                      'userrecord', 'customerlist', 'customerdata', 'personallyidentifiable')
_DATA_EXTENSIONS = set('''
    pem key p12 pfx der crt cer csr jks kdbx ppk pub sqlite sqlite3 db db3 mdb
    bak dump csv tsv xls xlsx parquet avro feather pdf doc docx ppt pptx zip gz tgz
    tar bz2 xz 7z rar jar war apk ipa exe dll dylib so a lib o obj pyc pyo class
    wasm bin png jpg jpeg gif webp heic tif tiff svg ico mp3 mp4 mov wav webm avi
    lock min bundle map env pkl pickle dat json jsonl ndjson tsv yaml yml xml log
'''.split())
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_CONTROL_BYTES = re.compile(rb'[\x00-\x08\x0b\x0e-\x1f\x7f]')
_MARKERS = ('.git', 'pyproject.toml', 'setup.py', 'setup.cfg', 'package.json', 'Cargo.toml',
            'go.mod', 'pubspec.yaml', 'Package.swift', 'pom.xml', 'build.gradle',
            'build.gradle.kts', 'CMakeLists.txt', 'Gemfile', 'mix.exs', 'composer.json',
            'project.godot', 'dune-project', 'WORKSPACE', 'MODULE.bazel')


def _safe_name(name):
    norm = unicodedata.normalize('NFKC', name)
    if (not norm or norm.startswith('.') or not norm.isprintable() or norm != norm.strip()
            or any(ch in norm for ch in '/\\:')):
        return False
    lower = norm.casefold()
    words = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', norm)
    words = set(re.findall(r'[a-z0-9]+', words.casefold()))
    compact = re.sub(r'[^a-z0-9]', '', lower)
    return (lower not in _SKIP_NAMES and not lower.startswith(('cmake-build-', 'venv-', 'virtualenv-'))
            and not words.intersection(_SENSITIVE_WORDS)
            and not any(phrase in lower or phrase in compact for phrase in _SENSITIVE_PHRASES)
            and not _DATA_EXTENSIONS.intersection(lower.split('.')[1:]))


@contextmanager
def _opened(name, flags, parent=None, mode=0o600):
    fd = os.open(name, flags, mode, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _absolute(path):
    path = Path(path)
    if '..' in path.parts:
        raise ValueError('parent traversal in root/cache path is not allowed')
    return Path('/').joinpath(*path.absolute().parts[1:])


def _mkdir_at(fd, name):
    try:
        os.mkdir(name, 0o700, dir_fd=fd)
    except FileExistsError:
        pass  # The following O_DIRECTORY | O_NOFOLLOW open validates the entry.


@contextmanager
def _directory(path, create=False, exclude=None):
    """Pin every component in turn; O_NOFOLLOW alone protects only the final one."""
    fd = os.open('/', _DIR)
    try:
        for part in path.parts[1:]:
            st = os.fstat(fd)
            if exclude is not None and os.path.samestat(exclude, st):
                raise ValueError('cache must not be inside the project')
            if create and (st.st_uid not in (0, os.geteuid())
                           or (st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX)):
                raise ValueError('cache has a writable or foreign-owned ancestor')
            try:
                child = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                _mkdir_at(fd, part)
                child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        if exclude is not None and os.path.samestat(exclude, os.fstat(fd)):
            raise ValueError('cache must not be the project root')
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _cache_directory(base, key, root_fd):
    with ExitStack() as stack:
        parent = stack.enter_context(_directory(base, create=True, exclude=os.fstat(root_fd)))
        st = os.fstat(parent)
        if st.st_uid != os.geteuid() or st.st_mode & 0o022:
            raise ValueError('cache base is not owned by the caller or is not protected from writes')
        for part in (_NAMESPACE, key):
            _mkdir_at(parent, part)
            parent = stack.enter_context(_opened(part, _DIR, parent))
            st = os.fstat(parent)
            if st.st_uid != os.geteuid() or st.st_mode & 0o077:
                raise ValueError('cache directory is not private')
        yield base / _NAMESPACE / key, parent


def _private_file(st):
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.geteuid()
            or st.st_mode & 0o077):
        raise ValueError('cache file must be a private, owned, single-link regular file')


@contextmanager
def _locked(parent):
    name = 'index.lock'  # Never unlink a live lock: all processes must lock the same inode.
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    with ExitStack() as stack:
        # Some filesystems race concurrent nonexclusive O_CREAT opens with ENOENT.
        try:
            fd = stack.enter_context(_opened(name, flags | os.O_CREAT | os.O_EXCL, parent))
        except FileExistsError:
            _private_file(os.stat(name, dir_fd=parent, follow_symlinks=False))
            fd = stack.enter_context(_opened(name, flags, parent))
        st = os.fstat(fd)
        _private_file(st)
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('timed out waiting for the project cache lock') from None
                time.sleep(min(0.025, remaining))
        if not os.path.samestat(st, os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise ValueError('cache lock was replaced')
        yield  # Closing fd releases flock, including on exceptional exit.


def _read_entry(parent):
    try:
        st = os.stat('index.json', dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None
    _private_file(st)
    if st.st_size > MAX_CACHE_BYTES:
        return None
    with _opened('index.json', _READ, parent) as fd:
        _private_file(os.fstat(fd))
        if _signature(st) != _signature(os.fstat(fd)):
            raise ValueError('cache file changed while opening')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            data = stream.read(st.st_size + 1)
        if len(data) != st.st_size or _signature(st) != _signature(os.fstat(fd)):
            raise ValueError('cache file changed while reading')
        return data


def _write_entry(parent, data):
    if len(data) > MAX_CACHE_BYTES:
        raise ValueError('graph exceeds cache byte limit')
    temp = 'write-' + secrets.token_hex(16)
    with _opened(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, parent) as fd:
        try:
            with os.fdopen(os.dup(fd), 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            os.replace(temp, 'index.json', src_dir_fd=parent, dst_dir_fd=parent)
            if _read_entry(parent) != data:
                raise OSError('cache write failed readback verification')
        finally:
            try:
                os.unlink(temp, dir_fd=parent)
            except FileNotFoundError:
                pass


def _app_source_slot(parts,i):
    # Role names can label an application, not a corpus of records. Only cross
    # this otherwise-denied slot for an explicitly named source tree; verify
    # the package descriptor via a pinned directory handle before descending.
    return i==1 and len(parts)>=3 and parts[0]=='apps' and parts[1] in _ROLE_COMPONENTS and parts[2] in ('src','lib')


def _normalize_scopes(scopes):
    if not isinstance(scopes, list) or not scopes:
        raise ValueError('one or more explicit relative source scopes are required')
    _limit('scope count', len(scopes), MAX_SCOPES)
    result = set()
    for raw in scopes:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('empty or invalid source scope')
        _limit('scope length', len(raw), 4096)
        path = Path(raw)
        _limit('scope depth', len(path.parts), MAX_DEPTH)
        if path.is_absolute() or any(not _safe_name(part) and not _app_source_slot(path.parts,i) for i,part in enumerate(path.parts)):
            raise ValueError('unsafe source scope; specify a relative source path without traversal')
        result.add(path.as_posix())
    return sorted(result)


def _is_project(root_fd):
    for marker in _MARKERS:
        try:
            st = os.stat(marker, dir_fd=root_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if ((marker == '.git' and stat.S_ISDIR(st.st_mode))
                or (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)):
            return True
    return False


def _limit(kind, value, maximum):
    if value > maximum:
        raise ValueError(f'{kind} limit exceeded ({maximum}); narrow the source scope')


def _signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _text(data):
    if _CONTROL_BYTES.search(data):
        return False
    try:
        data.decode('utf-8')
        return True
    except UnicodeDecodeError:
        return False


def _frame(digest, value):
    digest.update(len(value).to_bytes(8, 'big'))
    digest.update(value)


def _fingerprint(inputs, engine_id):
    digest = hashlib.sha256()
    _frame(digest, engine_id.encode('utf-8'))
    for name in sorted(inputs):
        _frame(digest, name.encode('utf-8'))
        _frame(digest, inputs[name])
    return digest.hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def _graph(value, snapshot=None):
    """Project a trusted extractor's JSON graph; exclude raw/source-bearing attributes."""
    if not isinstance(value, dict) or not all(isinstance(value.get(k), list) for k in ('nodes', 'edges')):
        raise ValueError('builder must return a graph with nodes and edges lists')
    prefix = str(snapshot) + '/' if snapshot is not None else None

    def clean(item):
        if isinstance(item, dict):
            result = {}
            for k, v in item.items():
                if not isinstance(k, str):
                    raise ValueError('graph attribute names must be strings')
                if re.sub('[^a-z0-9]', '', k.casefold()) not in _RAW_FIELDS:
                    result[k] = clean(v)
            return result
        if isinstance(item, (list, tuple)):
            return [clean(v) for v in item]
        if isinstance(item, str) and prefix and item.startswith(prefix):
            return item[len(prefix):]
        if item is None or isinstance(item, (str, int, float, bool)):
            return item
        raise ValueError('graph attributes must contain only JSON values')

    try:
        graph = {field: clean(value[field]) for field in ('nodes', 'edges')}
        if value.get('warnings'):
            warnings=value['warnings']
            if not isinstance(warnings,list) or len(warnings)>32 or any(not isinstance(w,str) for w in warnings):
                raise ValueError('invalid graph diagnostics')
            kept=sorted(set(w for w in warnings if w in _PUBLIC_NOTICES))
            if any(w not in _PUBLIC_NOTICES for w in warnings):
                kept.append('An extractor diagnostic was withheld; some structural evidence may be incomplete.')
            if kept: graph['warnings']=kept
        return graph
    except RecursionError as exc:
        raise ValueError('graph attributes are circular or too deeply nested') from exc


def _envelope(key, fingerprint, graph):
    payload = {'version': 1, 'key': key, 'fingerprint': fingerprint, 'graph': graph}
    payload['checksum'] = hashlib.sha256(_json(payload)).hexdigest()
    return _json(payload)


def _cached_graph(data, key, fingerprint):
    if data is None:
        return None
    try:
        entry = json.loads(data)
        if (not isinstance(entry, dict) or entry.get('version') != 1 or entry.get('key') != key
                or entry.get('fingerprint') != fingerprint):
            return None
        checksum = entry.pop('checksum')
        if checksum != hashlib.sha256(_json(entry)).hexdigest():
            return None
        return _graph(entry['graph'])
    except (KeyError, TypeError, ValueError, RecursionError):
        # Truncation, invalid JSON/schema, damaged content: rebuild, never use a partial graph.
        return None


def _collect(root_fd, scopes, supported):
    inputs = {}
    visited, candidates = set(), set()
    entries = total_bytes = 0
    suffixes = CODE_SUFFIXES.intersection((s if s.startswith('.') else '.' + s).lower()
                                         for s in supported if isinstance(s, str))

    def walk(parent, prefix):
        if prefix in visited:
            return
        visited.add(prefix)
        with os.scandir(parent) as listing:
            for entry in listing:
                visit(parent, entry.name, prefix, False)

    def visit(parent, name, prefix, explicit):
        nonlocal entries, total_bytes
        entries += 1
        _limit('directory entry count', entries, MAX_ENTRIES)
        rel = prefix + '/' + name if prefix else name
        if _safe_name(name):
            _limit('source depth', rel.count('/') + 1, MAX_DEPTH)
            st = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                with _opened(name, _DIR, parent) as child:
                    if not os.path.samestat(st, os.fstat(child)):
                        raise ValueError('source directory changed during selection')
                    walk(child, rel)
                return
            if (stat.S_ISREG(st.st_mode) and st.st_nlink == 1
                    and Path(name).suffix.lower() in suffixes):
                if rel in inputs:
                    return
                if rel in candidates:
                    if explicit:
                        raise ValueError('explicit source file is not text')
                    return
                candidates.add(rel)
                _limit('candidate file count', len(candidates), MAX_FILES)
                _limit('individual file byte', st.st_size, MAX_FILE_BYTES)
                total_bytes += st.st_size
                _limit('total input byte', total_bytes, MAX_TOTAL_BYTES)
                with _opened(name, _READ, parent) as fd:
                    if _signature(st) != _signature(os.fstat(fd)):
                        raise ValueError('source file changed during selection')
                    with os.fdopen(os.dup(fd), 'rb') as stream:
                        data = stream.read(st.st_size + 1)
                    if _signature(st) != _signature(os.fstat(fd)) or len(data) != st.st_size:
                        raise ValueError('source file changed during selection')
                if _text(data):
                    inputs[rel] = data
                    return
        if explicit:
            raise ValueError('explicit scope is not an eligible source file or directory')

    try:
        for scope in scopes:
            parts = Path(scope).parts
            if not parts:
                walk(root_fd, '')
                continue
            with ExitStack() as stack:
                parent = root_fd
                for i,part in enumerate(parts[:-1]):
                    role=_app_source_slot(parts,i)
                    if not _safe_name(part) and not role:
                        raise ValueError('unsafe scope component')
                    parent = stack.enter_context(_opened(part, _DIR, parent))
                    if role and not (_is_project(root_fd) and _is_project(parent)):
                        raise ValueError('role-named source scope requires root and package project markers')
                visit(parent, parts[-1], '/'.join(parts[:-1]), True)
    except OSError as exc:
        raise ValueError('source scope is missing, unsafe, unreadable, or changed during selection') from exc
    if not inputs:
        raise ValueError('no eligible source files in the requested scope')
    return inputs


def _same_cache_directory(path, fd):
    try:
        with _directory(path) as live:
            if os.path.samestat(os.fstat(live), os.fstat(fd)):
                return
    except OSError:
        pass
    raise ValueError('cache directory changed or was redirected')


def _remove_stage(parent, name, stage_fd):
    # FD-relative cleanup can never chmod or descend through a redirected pathname.
    # A stopped extraction may contain both the input tree and the parser's copy.
    remaining = 2 * 32_000

    def remove(directory, entry, child, depth):
        nonlocal remaining
        if depth > 40:
            raise ValueError('unexpected cache staging depth')
        st = os.fstat(child)
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise ValueError('cache staging directory is not private')
        os.fchmod(child, 0o700)
        with os.scandir(child) as listing:
            for item in listing:
                remaining -= 1
                if remaining < 0:
                    raise ValueError('unexpected cache staging size')
                if item.is_dir(follow_symlinks=False):
                    with _opened(item.name, _DIR, child) as nested:
                        remove(child, item.name, nested, depth + 1)
                else:
                    os.unlink(item.name, dir_fd=child)
        if not os.path.samestat(st, os.stat(entry, dir_fd=directory, follow_symlinks=False)):
            raise ValueError('cache directory changed or was redirected')
        os.rmdir(entry, dir_fd=directory)

    remove(parent, name, stage_fd, 0)


def _recover(parent):
    # A killed process cannot run finally. Only reap reserved names, under its OS lock.
    with os.scandir(parent) as listing:
        for i, item in enumerate(listing):
            if i >= 128:
                raise ValueError('unexpected number of cache staging entries')
            if re.fullmatch(r'snapshot-[0-9a-f]{32}', item.name):
                with _opened(item.name, _DIR, parent) as stage_fd:
                    _remove_stage(parent, item.name, stage_fd)
            elif re.fullmatch(r'write-[0-9a-f]{32}', item.name):
                _private_file(os.stat(item.name, dir_fd=parent, follow_symlinks=False))
                os.unlink(item.name, dir_fd=parent)


def _populate(directory, tree):
    for name, value in tree.items():
        if isinstance(value, dict):
            os.mkdir(name, 0o700, dir_fd=directory)
            with _opened(name, _DIR, directory) as child:
                _populate(child, value)
        else:
            with _opened(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, directory) as fd:
                with os.fdopen(os.dup(fd), 'wb') as stream:
                    stream.write(value)
                os.fchmod(fd, 0o400)
    os.fchmod(directory, 0o500)


@contextmanager
def _snapshot(parent, parent_fd, inputs):
    tree = {}
    for rel, content in inputs.items():
        branch = tree
        parts = rel.split('/')
        for part in parts[:-1]:
            branch = branch.setdefault(part, {})
        branch[parts[-1]] = content
    name = 'snapshot-' + secrets.token_hex(16)
    os.mkdir(name, 0o700, dir_fd=parent_fd)
    # The builder receives a read-only child. Its adjacent disposable workspace
    # is inside the same reserved stage and is recovered under the same lock.
    source = parent / name / 'source'
    with _opened(name, _DIR, parent_fd) as stage_fd:
        try:
            os.mkdir('source', 0o700, dir_fd=stage_fd)
            with _opened('source', _DIR, stage_fd) as fd:
                _populate(fd, tree)
                _same_cache_directory(source, fd)
                yield source
        finally:
            _remove_stage(parent_fd, name, stage_fd)


def _check_identities(*values):
    if any(not isinstance(x, str) or not x.strip() or len(x) > 4096 for x in values):
        raise ValueError('project and engine identity must be nonempty bounded strings')


@contextmanager
def _approved_selection(root, scopes, *, expected_root_stat=None):
    if not isinstance(root, (str, Path)) or not str(root).strip():
        raise ValueError('provide a nonempty project root')
    root = _absolute(root)
    with _directory(root) as root_fd:
        st = os.fstat(root_fd)
        if expected_root_stat is not None and not os.path.samestat(expected_root_stat, st):
            raise ValueError('checkout directory changed')
        home = Path.home()
        if (root == Path('/') or root in home.parents or os.path.samestat(st, home.stat())
                or (not _safe_name(root.name) and not (_APP_NAME.fullmatch(root.name) and _is_project(root_fd)))):
            raise ValueError('unsafe project root (home/filesystem roots are not allowed)')
        scopes = _normalize_scopes(scopes)
        if '.' in scopes and not _is_project(root_fd):
            raise ValueError('scope . requires a project marker; name a source file or directory instead')
        yield root, root_fd, st, scopes


def current_fingerprint(root: Path, scopes: list[str], engine_id: str, supported: set[str], *,
                        expected_root_stat: Optional[os.stat_result] = None) -> str:
    """Hash eligible inputs without caching; optionally require the caller's pinned root identity."""
    _check_identities(engine_id)
    with _approved_selection(root, scopes, expected_root_stat=expected_root_stat) as (root, root_fd, _, scopes):
        fingerprint = _fingerprint(_collect(root_fd, scopes, supported), engine_id)
        _verify_live(root, root_fd, scopes, supported, engine_id, fingerprint)
        return fingerprint


def get_index(root: Path, project: str, scopes: list[str], cache_base: Path,
              engine_id: str, supported: set[str],
              builder: Callable[[Path, list[str]], dict], *, bound: bool = False) -> tuple[dict, dict]:
    """Return ({nodes, edges}, {cache, files, fingerprint}); hash every selected byte.

    Scopes are explicitly approved POSIX paths relative to root. A recognized project
    marker is required for '.'. Unsafe, empty, over-limit, or changing selections
    raise ValueError; lock contention raises TimeoutError. Other I/O and builder
    failures propagate. cache_base must be caller-owned and disjoint from root.
    Change engine_id whenever extractor/normalizer semantics change. On a miss the
    entire selected snapshot is rebuilt, not just the files that changed. With
    bound=True the returned graph also identifies the verified producer checkout.
    """
    _check_identities(project, engine_id)
    cache_base = _absolute(cache_base)
    with _approved_selection(root, scopes) as (root, root_fd, st, scopes):
        if cache_base == root or root in cache_base.parents or cache_base in root.parents:
            raise ValueError('cache and project must be disjoint directories')
        identity = [str(root), project, int(st.st_dev), int(st.st_ino)]
        key = hashlib.sha256(_json([*identity, scopes])).hexdigest()
        with _cache_directory(cache_base, key, root_fd) as (directory, cache_fd), _locked(cache_fd):
            graph, meta = _index(root, root_fd, scopes, directory, cache_fd, key, engine_id, supported, builder)
            if bound:
                encoded = json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                graph = {**graph, 'checkout_id': hashlib.sha256(encoded).hexdigest()}
            return graph, meta


def _verify_live(root, root_fd, scopes, supported, engine_id, fingerprint):
    # A pinned directory may have been renamed, or the live tree edited during extraction.
    try:
        with _directory(root) as live:
            if (not os.path.samestat(os.fstat(root_fd), os.fstat(live))
                    or ('.' in scopes and not _is_project(live))):
                raise ValueError('project root or marker was replaced')
            current = _fingerprint(_collect(live, scopes, supported), engine_id)
    except (OSError, ValueError) as exc:
        raise ValueError('project source changed during indexing; retry') from exc
    if current != fingerprint:
        raise ValueError('project source changed during indexing; retry')


def _index(root, root_fd, scopes, directory, cache_fd, key, engine_id, supported, builder):
    _recover(cache_fd)
    inputs = _collect(root_fd, scopes, supported)
    fingerprint = _fingerprint(inputs, engine_id)
    meta = {'cache': 'miss', 'files': len(inputs), 'fingerprint': fingerprint,
            'rebuild_strategy': 'full_scope'}
    graph = _cached_graph(_read_entry(cache_fd), key, fingerprint)
    data = None
    if graph is None:
        with _snapshot(directory, cache_fd, inputs) as tmp:
            graph = _graph(builder(tmp, sorted(inputs)), tmp)
        data = _envelope(key, fingerprint, graph)
    else:
        meta['cache'] = 'hit'
        meta['rebuild_strategy'] = 'verified_cache_reuse'
    del inputs
    _verify_live(root, root_fd, scopes, supported, engine_id, fingerprint)
    _same_cache_directory(directory, cache_fd)
    if data is not None:
        _write_entry(cache_fd, data)
    return graph, meta
