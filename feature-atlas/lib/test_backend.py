"""Integration tests for the real, offline Feature Atlas Graphify adapter."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class BackendTests(unittest.TestCase):
    def setUp(self):
        module = Path(__file__).with_name("graph_backend.py")
        self.assertTrue(module.is_file(), "Graphify adapter is not implemented")
        spec = importlib.util.spec_from_file_location("atlas_graph_backend", module)
        assert spec is not None and spec.loader is not None, 'cannot load the packaged graph adapter'
        self.backend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.backend)

    def snapshot(self, sources):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        for rel, source in sources.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        return root

    def test_python_imported_call_points_to_the_callee(self):
        sources = {"notify.py": "def send_notice(value):\n    return value\n",
                   "visits.py": "from notify import send_notice\n\ndef book_visit(value):\n    return send_notice(value)\n",
                   "qualified.py": "import notify\n\ndef deliver(value):\n    return notify.send_notice(value)\n",
                   "decoy.py": "def send_notice(value): return value\n"}
        root = self.snapshot(sources)
        result = self.backend.extract(root, list(sources))
        locations = {n["id"]: (n["label"], n["file"], n["line"]) for n in result["nodes"]}
        calls = {(locations[e["source"]], locations[e["target"]], e["confidence"]) for e in result["edges"] if e["relation"] == "calls"}
        callee = ("send_notice()", "notify.py", 1)
        self.assertEqual(calls, {(("book_visit()", "visits.py", 3), callee, "EXTRACTED"),
                                 (("deliver()", "qualified.py", 3), callee, "EXTRACTED")})


    def test_disposable_parser_starts_without_site_or_pth_hooks(self):
        # Observe the real launch, not a substitute parser or synthetic result.
        root = self.snapshot({"app.py": "def boot(): pass\n"})
        with mock.patch.object(subprocess, "run", wraps=subprocess.run) as observe:
            result = self.backend.extract(root, ["app.py"])
        self.assertIn("boot()", [n["label"] for n in result["nodes"]])
        argv = observe.call_args.args[0]
        self.assertTrue(any(arg.startswith("-") and "S" in arg for arg in argv[1:]))

    def test_read_only_snapshot_remains_untouched(self):
        sources = {"app.py": "def untouched(): return 42\n"}
        root = self.snapshot(sources)
        (root / "app.py").chmod(0o400)
        root.chmod(0o500)
        self.addCleanup(root.chmod, 0o700)
        result = self.backend.extract(root, list(sources))
        self.assertIn("untouched()", [n["label"] for n in result["nodes"]])
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["app.py"])

    def test_parser_work_is_owner_only_and_discarded_on_return(self):
        base = self.snapshot({"input/src/nested/hello.py": "def hello(): return 1\n"}).resolve()
        modes = {}
        run = subprocess.run

        def observe(*args, **kwargs):
            result = run(*args, **kwargs)
            for tree in (Path(kwargs["cwd"]), Path(kwargs["env"]["TMPDIR"])):
                for path in (tree, *tree.rglob("*")):
                    modes[path.relative_to(base)] = path.stat().st_mode & 0o777
            return result

        old_umask = os.umask(0)
        try:
            with mock.patch.object(subprocess, "run", side_effect=observe):
                graph = self.backend.extract(base / "input", ["src/nested/hello.py"])
        finally:
            os.umask(old_umask)
        self.assertIn("hello()", [n["label"] for n in graph["nodes"]])
        self.assertTrue(modes)
        self.assertEqual({str(p): oct(mode) for p, mode in modes.items() if mode & 0o077}, {})
        self.assertEqual({p.name for p in base.iterdir()}, {"input"})


    def test_ids_do_not_depend_on_checkout_order_or_a_new_colliding_filename(self):
        primary = {"a-b/a_b.py": "def shared(): return 1\n"}
        others = {"a_b/a-b.py": "def shared(): return 2\n", "a_b/a-b.ts": "export function shared() { return 3; }\n"}
        solo = self.backend.extract(self.snapshot(primary), list(primary))
        all_sources = {**primary, **others}
        combined = self.backend.extract(self.snapshot(all_sources), list(all_sources))
        renamed_checkout = self.backend.extract(self.snapshot(all_sources), list(reversed(all_sources)))
        self.assertEqual(combined, renamed_checkout)
        self.assertEqual(len({n["id"] for n in combined["nodes"]}), len(combined["nodes"]))
        self.assertEqual({n["label"]: n["id"] for n in solo["nodes"]},
                         {n["label"]: n["id"] for n in combined["nodes"] if n["file"] in primary})
        self.assertEqual({n["file"] for n in combined["nodes"] if n["label"] == "shared()"}, set(all_sources))

    def test_oversized_selected_source_is_rejected_without_a_partial_graph(self):
        root = self.snapshot({"huge.py": "#" * ((1 << 20) + 1)})
        with self.assertRaisesRegex(ValueError, "limit"):
            self.backend.extract(root, ["huge.py"])

    def test_long_identifiers_get_bounded_display_names_not_collapsed_identities(self):
        fn = "symbol_" + "x" * 512
        sources = {"many.py": f"def {fn}a(): return 1\ndef {fn}b(): return 2\n"}
        result = self.backend.extract(self.snapshot(sources), list(sources))
        symbols = [node for node in result["nodes"] if node["kind"] != "file"]
        self.assertEqual(len(symbols), 2)
        self.assertEqual(len({node["id"] for node in symbols}), 2)
        self.assertLessEqual(max(len(n["label"]) for n in symbols), 180)

    def test_fanout_above_the_output_budget_fails_not_truncates(self):
        import contextlib, io
        from graphify.extract import extract as upstream
        sources = {"sample.py": "def one(): return 1\ndef two(): return one()\n"}
        root = self.snapshot(sources)
        work = self.snapshot({})
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            raw = upstream([root / "sample.py"], cache_root=work, root=root, parallel=False)
        for limit in ("MAX_NODES", "MAX_EDGES"):
            with self.subTest(limit=limit), mock.patch.object(self.backend, limit, 1, create=True):
                with self.assertRaisesRegex(ValueError, "output.*limit"):
                    self.backend._project(raw, set(sources))

    def test_runtime_pin_drift_is_rejected_before_extraction(self):
        from importlib.metadata import version
        for package in ("graphifyy", "tree-sitter-python", "tree-sitter-swift", "networkx"):
            def observed(name):
                return "0.unpinned" if name == package else version(name)
            with self.subTest(package=package), mock.patch("importlib.metadata.version", side_effect=observed):
                with self.assertRaisesRegex(RuntimeError, "pin"):
                    self.backend._verify_runtime()

    def test_partial_parse_surfaces_a_safe_warning_not_source_or_temp_paths(self):
        root = self.snapshot({"broken.py": "def ok(): return 1\n\ndef broken(\n    return (\n# PRIVATE_FIXTURE_TEXT\n"})
        result = self.backend.extract(root, ["broken.py"])
        self.assertIn("ok()", [n["label"] for n in result["nodes"]])
        self.assertTrue(any("partial" in w.lower() or "syntax" in w.lower() for w in result.get("warnings", [])))
        payload = json.dumps(result)
        self.assertNotIn("PRIVATE_FIXTURE_TEXT", payload)
        self.assertNotIn(str(root), payload)

    def test_dart_inheritance_is_directional_and_disclosed_as_regex(self):
        sources = {"lib/base.dart": "class Panel {}\n",
                   "lib/view.dart": "import 'base.dart';\nclass Chart extends Panel {}\n"}
        result = self.backend.extract(self.snapshot(sources), list(sources))
        labels = {n["id"]: (n["label"], n["file"], n["line"]) for n in result["nodes"]}
        inherits = [(labels[e["source"]], labels[e["target"]]) for e in result["edges"] if e["relation"] == "inherits"]
        self.assertEqual(inherits, [(("Chart", "lib/view.dart", 2), ("Panel", "lib/base.dart", 1))])
        self.assertTrue(any("regex" in w.lower() and "not" in w.lower() and "ast" in w.lower() for w in result.get("warnings", [])))

    def test_resolver_cannot_consume_ancestor_settings_or_an_unselected_config(self):
        sources = {"src/notify.ts": "export function privateSend() { return 1; }\n",
                   "src/caller.ts": "import {privateSend} from '#private/notify';\nexport function deliver() { return privateSend(); }\n"}
        outer = self.snapshot({"scope/" + name: text for name, text in sources.items()})
        root = outer / "scope"
        (outer / "tsconfig.json").write_text(json.dumps({"compilerOptions": {"baseUrl": "./scope", "paths": {"#private/*": ["src/*"]}}}))
        config = root / "tsconfig.json"
        for inside in (False, True):
            if inside:
                config.write_text(json.dumps({"compilerOptions": {"baseUrl": ".", "paths": {"#private/*": ["src/*"]}}}))
            with self.subTest(unselected_config=inside):
                result = self.backend.extract(root, list(sources))
                self.assertIn("deliver()", [n["label"] for n in result["nodes"]])
                self.assertNotIn("calls", [e["relation"] for e in result["edges"]])

    def test_typescript_and_javascript_grammars_record_real_calls(self):
        variants = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
        sources = {"lib/measure.ts": "export function measure(): number { return 42; }\n"}
        for suffix in variants:
            name = suffix[1:]
            typ = ": number" if suffix in (".ts", ".mts", ".cts") else ""
            return_value = "<b>{measure()}</b>" if suffix in (".tsx", ".jsx") else "measure()"
            sources["lib/view_" + name + suffix] = ("import { measure } from './measure';\n" +
                f"export function show_{name}(){typ} {{ return {return_value}; }}\n")
        result = self.backend.extract(self.snapshot(sources), list(sources))
        labels = {n["id"]: n["label"] for n in result["nodes"]}
        calls = {(labels[e["source"]], labels[e["target"]]) for e in result["edges"] if e["relation"] == "calls"}
        for suffix in variants:
            with self.subTest(suffix=suffix):
                self.assertIn((f"show_{suffix[1:]}()", "measure()"), calls)

    def test_additional_mobile_and_service_grammars_emit_direct_calls(self):
        snippets = {
            ".go": "package demo\nfunc leafGo() int { return 1 }\nfunc useGo() int { return leafGo() }\n",
            ".rs": "fn leafRs() -> u32 { 1 }\nfn useRs() -> u32 { leafRs() }\n",
            ".swift": "func leafSwift() -> Int { return 1 }\nfunc useSwift() -> Int { return leafSwift() }\n",
            ".kt": "fun leafKt(): Int = 1\nfun useKt(): Int { return leafKt() }\n",
        }
        sources = {"src/file" + ext: code for ext, code in snippets.items()}
        result = self.backend.extract(self.snapshot(sources), list(sources))
        lookup = {n["id"]: (n["label"], n["file"]) for n in result["nodes"]}
        calls = {(lookup[e["source"]], lookup[e["target"]]) for e in result["edges"] if e["relation"] == "calls"}
        for ext in snippets:
            suffix = ext[1:].title()
            path = "src/file" + ext
            with self.subTest(ext=ext):
                self.assertIn((("use" + suffix + "()", path), ("leaf" + suffix + "()", path)), calls)


if __name__ == "__main__":
    unittest.main()
