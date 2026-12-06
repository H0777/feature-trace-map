"""Feature Atlas adapter for the pinned, local Graphify structural extractor."""
from __future__ import annotations

import contextlib
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


ENGINE_ID = "graphifyy==0.9.127@0d369afe6710eb9dd22366fcca1ee28024083235/atlas-structural-v1"
SUPPORTED = frozenset({".py", ".dart", ".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs",
                       ".go", ".rs", ".swift", ".kt"})
# Provisioned from PyPI wheels matching the pinned upstream uv.lock. No
# `graphify install`, optional hosted/semantic SDK, browser, or automatic fetch.
_PINS = {"graphifyy": "0.9.127", "networkx": "3.7", "tree-sitter": "0.25.2",
         "tree-sitter-python": "0.25.0", "tree-sitter-javascript": "0.25.0",
         "tree-sitter-typescript": "0.23.2", "tree-sitter-go": "0.25.0",
         "tree-sitter-rust": "0.24.2", "tree-sitter-kotlin": "1.1.0", "tree-sitter-swift": "0.7.4"}
MAX_FILES = 1_000
MAX_FILE_BYTES = 1 << 20
MAX_TOTAL_BYTES = 16 << 20
MAX_LABEL = 180
MAX_NODES = 30_000
MAX_EDGES = 90_000
MAX_GRAPH_BYTES = 24 << 20


class _OutputLimit(ValueError):
    """Stop the whole build rather than handing callers a truncated graph."""


def _confine(work: Path, root: Path) -> None:
    """Irreversible kernel confinement, in the disposable macOS worker only."""
    import ctypes

    if sys.platform != "darwin":
        raise RuntimeError("the installed backend requires the macOS sandbox")
    # Explicitly separate the read-only corpus, installed parser code, and the
    # one disposable writable directory. Ancestor config files are not visible
    # even to upstream metadata probes (Path.is_file), and clients cannot spawn.
    def subpath(path):
        return "(subpath " + json.dumps(str(path), ensure_ascii=False) + ")"

    reads = " ".join(subpath(path) for path in (root, work, sys.base_prefix, sys.prefix))
    profile = ("(version 1)(allow default)(deny network*)(deny process-fork)(deny process-exec)"
               f"(deny file-read*)(allow file-read* {reads} (literal \"/dev/null\"))"
               f"(deny file-write*)(allow file-write* {subpath(work)} (literal \"/dev/null\"))")
    lib = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
    activate = lib.sandbox_init
    activate.argtypes = (ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p))
    activate.restype = ctypes.c_int
    error = ctypes.c_char_p()
    if activate(profile.encode(), 0, ctypes.byref(error)) != 0:
        raise RuntimeError("could not activate the offline extraction sandbox")


def _project(raw, files):
    # Upstream IDs can be re-salted when a newly added file has a colliding
    # stem. Use relative provenance for identity, and upstream IDs ONLY for
    # edge resolution. Never match labels to manufacture a target.
    if len(raw["nodes"]) > MAX_NODES or len(raw["edges"]) > MAX_EDGES:
        raise _OutputLimit("Graphify output limit exceeded; narrow the scope")
    groups = defaultdict(set)
    for obj in raw["nodes"]:
        path, label, old = obj.get("source_file"), obj.get("label"), obj.get("id")
        if path not in files or obj.get("file_type") != "code" or not old or not label:
            continue
        pos = re.fullmatch(r"L([1-9][0-9]{0,8})", obj.get("source_location") or "")
        line = int(pos[1]) if pos else None
        if label == Path(path).name:
            kind = "file"
        elif obj.get("_callable_class"):
            kind = "type"
        elif obj.get("_callable"):
            kind = "method" if label.startswith(".") else "callable"
        else:
            kind = "symbol"
        groups[path, kind, label].add((line, old))
    nodes, remap = [], defaultdict(set)
    for (path, kind, label), occurrences in sorted(groups.items()):
        for ordinal, (line, old) in enumerate(sorted(occurrences, key=lambda pair: (pair[0] or 0, pair[1]))):
            identity = json.dumps([path, kind, label, ordinal], separators=(",", ":")).encode()
            uid = "g:" + hashlib.sha256(identity).hexdigest()
            display = "".join(ch if ch.isprintable() else " " for ch in label[:MAX_LABEL])
            if len(label) > MAX_LABEL:
                display = display[:-1] + "…"
            nodes.append({"id": uid, "label": display, "file": path, "line": line, "kind": kind})
            remap[old].add(uid)
    resolved = {old: next(iter(ids)) for old, ids in remap.items() if len(ids) == 1}
    edges = sorted({(resolved[e["source"]], resolved[e["target"]], e["relation"], e["confidence"])
                    for e in raw["edges"] if e["source"] in resolved and e["target"] in resolved})
    result = {"nodes": nodes, "edges": [dict(zip(("source", "target", "relation", "confidence"), e)) for e in edges]}
    warnings = []
    if len(resolved) != len(remap):
        warnings.append("Edges with ambiguous upstream identifiers were omitted.")
    if any(Path(n).suffix.lower() == ".dart" for n in files):
        warnings.append("Dart uses Graphify's regex structural extractor, not a Dart AST; calls and imports can be incomplete.")
    if warnings:
        result["warnings"] = warnings
    return result


def _verify_runtime():
    from importlib.metadata import PackageNotFoundError, version
    try:
        for distribution, expected in _PINS.items():
            if version(distribution) != expected:
                raise RuntimeError("offline parser runtime pin mismatch")
    except PackageNotFoundError:
        raise RuntimeError("a pinned offline parser distribution is missing") from None


def _worker():
    import sysconfig

    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and sys.prefix != sys.base_prefix):
        raise RuntimeError("the parser requires an isolated, no-site virtual environment")
    root, work = Path.cwd(), Path(os.environ["TMPDIR"])
    _confine(work, root)
    # Python 3.14 knows the venv prefix even with -S. Add its two trusted
    # package directories literally, without running .pth or sitecustomize.
    for key in ("purelib", "platlib"):
        site_packages = sysconfig.get_path(key)
        if site_packages not in sys.path:
            sys.path.append(site_packages)
    _verify_runtime()
    from graphify.extract import extract as graphify_extract
    names = json.load(sys.stdin)
    # Diagnostic messages may quote arbitrary source paths or text. Classify
    # upstream notices, but never store, forward or replay their contents.
    class Notices:
        syntax = other = False

        def write(self, text):
            if "had syntax errors" in text:
                self.syntax = True
            elif "warning:" in text.lower():
                self.other = True
            return len(text)

        def flush(self):
            pass

    notices = Notices()
    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(notices):
        raw = graphify_extract([Path(n) for n in names], root=root, cache_root=work, parallel=False)
    graph = _project(raw, frozenset(names))
    if raw.get("failed_sources") or raw.get("skipped_sources"):
        graph.setdefault("warnings", []).append("Graphify did not extract every selected source file.")
    if notices.syntax:
        graph.setdefault("warnings", []).append("Graphify reported syntax errors; the structural graph is partial.")
    if notices.other:
        graph.setdefault("warnings", []).append("Graphify reported a structural extraction warning; some files may have no symbols.")
    payload = json.dumps(graph, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_GRAPH_BYTES:
        raise _OutputLimit("Graphify output limit exceeded; narrow the scope")
    sys.stdout.buffer.write(payload)


def extract(root: Path, files: list[str]) -> dict:
    """Extract selected files; launch with the isolated Graphify venv's Python."""
    root = root.resolve(strict=True)
    if len(files) > MAX_FILES:
        raise ValueError("Graphify file count limit exceeded; narrow the scope")
    names = set()
    total = 0
    for n in files:
        if not isinstance(n, str) or not n or len(n) > 4096 or "\\" in n or any(ord(c) < 32 or ord(c) == 127 for c in n):
            raise ValueError("invalid snapshot path")
        path = Path(n)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != n or (root / path).resolve() != root / path:
            raise ValueError("invalid snapshot path")
        if path.suffix.lower() not in SUPPORTED or n in names:
            continue
        info = (root / path).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("snapshot source must be a regular, single-link file")
        total += info.st_size
        if info.st_size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError("Graphify input byte limit exceeded; narrow the scope")
        names.add(n)
    names = sorted(names)
    if not names:
        return {"nodes": [], "edges": []}
    # Adjacent to the read-only input, inside the cache's per-build stage.
    # Direct callers likewise own the parent if this process cannot finalize.
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".atlas-graphify-") as work:
        # Even an accidentally non-normalized input directory cannot smuggle
        # settings or unselected modules into Graphify's filesystem resolvers.
        corpus = Path(work) / "source"
        private = Path(work) / "tmp"
        corpus.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        for n in names:
            target = corpus / n
            # mkdir(parents=True) does not apply mode to intermediate parents.
            parent = corpus
            for part in Path(n).parts[:-1]:
                parent /= part
                parent.mkdir(mode=0o700, exist_ok=True)
            # The caller owns this immutable checkout. Recheck a bounded read
            # rather than copying an unbounded stream if that contract breaks.
            with (root / n).open("rb") as source:
                data = source.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise ValueError("Graphify input byte limit exceeded; narrow the scope")
            with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "wb") as copy:
                copy.write(data)
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve()), "--worker"], cwd=corpus,
            env={"HOME": str(private), "TMPDIR": str(private), "PATH": ""}, umask=0o077,
            input=json.dumps(names).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120,
        )
    if result.returncode == 65:
        raise ValueError("Graphify output limit exceeded; narrow the scope")
    if result.returncode:
        raise RuntimeError("Offline Graphify worker failed; check its pinned runtime")
    return json.loads(result.stdout)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    try:
        _worker()
    except _OutputLimit:
        sys.exit(65)
