# Feature Atlas

[الدليل بالعربي](references/usage-ar.md) · [Booking example](../examples/booking/)

`trace` starts with a feature in the Markdown map and finds symbols and relationships in the file named by its product record. `impact` goes the other way: given a file, it separates features that name the file from features one code relation away and from dependencies recorded only in the product map. Graphify reads the selected source; it does not run it. The original [Living Feature Map](../README.md) remains a standalone, standard-library tool.

## Set up a trusted tool checkout

The scoped code analyzer in this release targets **macOS on Apple Silicon with CPython 3.14**. Use the standard GIL-enabled build, not free-threaded Python (`3.14t`). The parser uses a macOS sandbox and a dedicated virtual environment. Linux, Windows and Intel Mac are not verified targets of this distribution. The original map does not need this environment.

From the **root of this repository** in a location you control, create a new virtual environment. The download needs network access; using the analyzer afterwards does not. Keep the whole checkout together: `feature-atlas/lib/living_map.py` is a relative link to the original `scripts/map.py`.

```sh
python3.14 -m venv feature-atlas/venv
feature-atlas/venv/bin/python -Im pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --no-deps --require-hashes -r feature-atlas/requirements-macos-arm64.lock
ATLAS="$(pwd -P)/feature-atlas/bin/feature-atlas"
DEMO="$(pwd -P)/examples/booking"
```

The lock contains the wheels used by this structural adapter, not the full upstream Graphify CLI. `pip check` reports omitted dependencies of the full distribution; use the Atlas tests below to verify this subset. The adapter targets [Graphify v0.9.127](https://github.com/Graphify-Labs/graphify/releases/tag/v0.9.127), commit `0d369afe6710eb9dd22366fcca1ee28024083235`; its package name on [PyPI](https://pypi.org/project/graphifyy/0.9.127/) is `graphifyy`. This repository does not vendor upstream code or wheels. Keep this environment separate from the project you inspect. If the tool checkout moves, recreate the virtual environment.

## Try the booking example

```sh
"$ATLAS" check  --root "$DEMO"
"$ATLAS" trace  --root "$DEMO" --feature confirm-booking --scope src --mermaid
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src
"$ATLAS" search --root "$DEMO" --query 'تأكيد' --scope src
"$ATLAS" trace  --root "$DEMO" --feature confirm-booking --scope src --bindings feature-atlas-symbols.json --format html
```

`check` reports project `atlas-demo`, revision `3`. The trace includes the call from `src/booking.py:3` to `src/notices.py:1`. For a change to `src/notices.py`, the three relevant `impact` fields are:

```json
{"direct_features":["notice-delivery"],"one_hop_features":["confirm-booking"],"product_dependents":["reminder-plan"]}
```

These commands do not change the example. `reminder-plan` stays `planned`; `acceptance_proven` is `false`. A call in the graph is not proof that a notification was delivered. The JSON `result.mermaid` field contains the optional diagram; no diagram file is created.

## Committed changes and exact symbols

For an **approved Git checkout whose `--root` is the Git root**, `impact --diff BASE..HEAD --scope src` reports eligible changed source paths and their *possible* impact. It uses two local commits; it does not fetch, run the code, or analyze uncommitted edits. Selected source bytes are hashed locally and compared with the committed `HEAD` tree without `git status` or clean filters; a mismatch fails the request. An actively changing checkout cannot be made atomic by repeated verification; do not edit it during a query. Deleted/renamed paths have no historical graph; existing product records referring to deleted files may also prevent the original map engine from reading the map. Excluded paths are counted without revealing their names. The `--limit` option can omit changed-file entries; inspect `omitted_file_count`. This is a current-graph analysis, not a historical call graph or a test result.

The original map records a source **file**. For an exact symbol, add a separate, explicitly selected JSON sidecar in the checkout root, as in [`examples/booking/feature-atlas-symbols.json`](../examples/booking/feature-atlas-symbols.json), then use `trace --bindings feature-atlas-symbols.json --scope src`. An entry specifies `feature`, `file`, `label`, `kind`, and starting `line`. If the exact symbol disappears or becomes ambiguous, Atlas reports `symbol_not_found_in_scope` and does not fall back to every symbol in the file. `impact --file src/booking.py --symbol 'confirm_booking()' --line 3 --bindings feature-atlas-symbols.json --scope src` distinguishes exact bound features from unbound file-level possibilities. A *file* diff cannot establish which symbol's behavior changed.

## Test report and offline output

`--test-results relative/report.json` is optional for `trace` and `impact` with an approved code scope. The report is **imported, not executed or certified**; its `scope_fingerprint` and `checkout_id` must equal the values from a fresh `index --scope ...` for that checkout. The schema is `{"version":1,"scope_fingerprint":"<64 hex>","checkout_id":"<64 hex>","runs":[{"feature":"confirm-booking","test":"test_confirmation","status":"passed","file":"src/test_booking.py"}]}`. Replace both placeholders with exact values, supply a single-link regular JSON file, and keep test names free of secrets. `passed`, `failed`, and `skipped` are reported separately, including zero results; for `impact --diff`, report counts consider all eligible changed files even when `--limit` hides some entries. **`--limit` bounds impact displays, not `test_evidence.features`: all related imported test runs (up to the report's 500-run cap) remain visible so failures are not hidden.** In exact-symbol queries, unbound file/neighbor candidates are related with their uncertainty retained, not treated as exact bindings. No status changes `acceptance_proven: false`. The test file name is a reported reference, not proof that Atlas opened or ran it.

JSON is the default stdout format. Add `--format html` to `trace` or `impact` for a local, escaped, script-free HTML view on stdout; write it only to an owner-approved destination if needed. The workflow under [`ci/manual-validation.yml`](ci/manual-validation.yml) is an **inactive template**; copying it into `.github/workflows/` and enabling a hosted macOS runner requires an explicit owner decision. It does not test private applications.

## Use a different project

Point the trusted launcher at one **physical, nonsymlinked checkout** using `--root`. Repeat `--scope` only for approved source files or directories relative to that root. You can `index` without initializing a product map. `trace` or `search` without `--scope` consults only the product layer; it does not establish that the code contains no matching symbols.

Choose an existing map explicitly with `--project ID --map relative/file.md`, or place an owner-approved `feature-atlas.json` in the project root:

```json
{"version":1,"project":"demo","map":"FEATURES.md"}
```

| Commands | Purpose |
| --- | --- |
| `read`, `check` | Read the revision and the checkout-bound write token; `check` requires an initialized map. |
| `index`, `search` | Build or reuse a scoped code index; search keeps product, anchor and code matches separate. |
| `trace`, `impact` | Follow recorded-file or code relationships, keeping possible impact distinct from tested behavior. |
| `init`, `apply`, `sync` | Designated writer only. Supply `--writer-approved --expect TOKEN` from a fresh Atlas `read`. `apply` and `sync` take one full product record on stdin. `sync` for a `source` record needs a scope containing the evidence file. |

The original map CLI and Atlas share the Markdown format, **not write tokens**. An Atlas token is bound to the project, checkout, path and current file contents; neither the native digest nor the literal `missing` is an Atlas write token. Do not retry writes blindly. If Atlas reports `scope_changed_after_write`, the map was saved and verified; recheck the checkout and run `trace`, not `sync`. Never remove a foreign writer lock.

## Analysis limits

- A recorded source file is a starting point, not a claim that every symbol in it implements the feature. Missing edges do not rule out impact, especially across unselected files or dynamic calls.
- Extracts Python, JavaScript/TypeScript, Go, Rust, Swift and Kotlin in the supported scope. Dart uses Graphify's regex-based structural extractor, not a Dart AST. Inspect warnings even on cache hits.
- Up to 64 scopes, 1,000 candidate files, 1 MiB per file and 16 MiB of total input. Narrow the scope instead of including a whole home directory, backups, exports or customer data. Filename/content filters are not proof that a source file is free of secrets.
- Derived metadata stays under `~/.cache/feature-atlas/v1/`. The response marks `graph.rebuild_strategy` as `full_scope` on a miss and `verified_cache_reuse` on a hit. **File-level incremental extraction is not implemented**: even one changed file rebuilds the selected scope to preserve cross-file edges. An interrupted build can leave private temporary source files until the next query for the same checkout and scope. Processes running under the same OS account share its filesystem permissions. Linux and Windows remain unverified; do not claim cross-platform support or an edit-speedup from the synthetic benchmark.

## Run the tests

From the repository root, after the setup above:

```sh
python3 -IB scripts/test_map.py
feature-atlas/venv/bin/python -IB -m unittest discover -s feature-atlas/lib -p 'test_*.py'
```

The tests use synthetic data, the pinned parser and the repository's launcher. They do not deploy an application or verify delivery of a notification.
