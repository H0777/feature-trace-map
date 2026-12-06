# Living Feature Map

[العربية](README.ar.md) · [Map demo](examples/demo.py) · [Feature Atlas setup](feature-atlas/README.md)

Keep product decisions in the project that owns them. Living Feature Map stores feature records, their links and their revision history in one Markdown file. Feature Atlas is an optional tool for checking where a recorded feature appears in the source code.

| Question | Tool |
| --- | --- |
| What did we decide? When did the reminder become linked to booking? | `living-feature-map`: read the project map and its history. |
| Which function calls the notice sender? What could a change to that file affect? | `feature-atlas`: run `trace` or `impact` on selected source files. |

A product link describes a decision. A code link describes a relationship found in the selected files. Neither is a test of the running application.

## Try the map

From the repository root, with Python 3.9 or newer:

```sh
python3 examples/demo.py
python3 scripts/test_map.py
```

The demo creates a temporary project, links a planned reminder to booking and notifications, and prints the map. It does not edit your project or need extra packages.

## CLI reference

From this repository, save the path to `map.py` before switching to the **root of the project whose map you want to use**:

```sh
MAP_TOOL="$(pwd -P)/scripts/map.py"
```

Choose one project ID and one Markdown path. The following example uses `demo` and `docs/feature-map.md`. Run it in the target project, not the tool checkout. For a new map, create its parent directory first. `read` does not create a file.

```sh
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
```

Only the designated writer should run `init` or `apply`. For an **absent** map, initialize with `--expect missing`. For an existing Markdown file, use the exact `token` from `read` instead. Initialization preserves existing prose and baseline diagrams.

```sh
python3 "$MAP_TOOL" init --project demo --map docs/feature-map.md --expect missing
```

Save the following complete record as `record.json` outside the tracked files. `@project` is appropriate here because release notes apply to the whole project. For a feature-specific link use an existing feature ID or baseline anchor instead.

```json
{"id":"release-notes","title":"Project release notes","links":["@project"],"status":"planned"}
```

Read the map again. Set `TOKEN` to the exact `token` it returns, then apply the record and verify the result:

```sh
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
python3 "$MAP_TOOL" apply --project demo --map docs/feature-map.md --expect "$TOKEN" < record.json
python3 "$MAP_TOOL" check --project demo --map docs/feature-map.md
```

`apply` replaces the entire record for an ID. Keep links you still want; an identical record adds no revision. `status: source` also requires a relative `source` path to a real file. It records inspected source, not acceptance of the feature. Don't put secrets or personal data in a record: earlier values stay in the history.

## Optional: trace a feature into code

After [setting up Feature Atlas](feature-atlas/README.md) on an Apple Silicon Mac with standard CPython 3.14, run these commands from the tool repository root:

```sh
feature-atlas/bin/feature-atlas trace --root examples/booking --feature confirm-booking --scope src
feature-atlas/bin/feature-atlas impact --root examples/booking --file src/notices.py --scope src
```

In the [booking example](examples/booking/), `confirm_booking()` calls `send_notice()`. For `src/notices.py`, `impact` lists `notice-delivery` because its record names the file, `confirm-booking` because of the call, and `reminder-plan` only because it is linked to booking in the map. The reminder stays planned; neither command tests notification delivery. You do not need Atlas to use the original map.

The optional Atlas also accepts a committed Git `impact --diff BASE..HEAD` on a clean selected source scope, an explicit [symbol binding](examples/booking/feature-atlas-symbols.json), and an imported test report kept separate from structural evidence. `trace` and `impact` can print an offline HTML report with `--format html`. See the [Atlas guide](feature-atlas/README.md) for exact inputs and safety limits. File-level incremental extraction and Linux/Windows support are **not** claimed; the [manual CI template](feature-atlas/ci/manual-validation.yml) is not active.

### Offline report preview

![Feature Atlas report for the synthetic booking example](docs/report-preview.png)

The report is a local, script-free view of the selected map, code relationships and optional test claims. This image uses the synthetic booking example; the report never proves that a feature passed acceptance.

## Working with a team

Commit the map alongside the change it describes. Use a single writer for the project and re-read before editing. Locks coordinate writers on one filesystem, not independent copies on different machines. If copies diverge, keep both, compare their records and reapply the intended change to the current map. Never remove another writer's lock or edit the generated history to force a check to pass.

The tools do not watch files, push changes, deploy applications or coordinate offline copies. The repository contains synthetic examples and has no separate open-source license.
