# Feature Trace Map

[العربية](README.ar.md) · [Booking example](examples/booking/) · [Logo files](docs/brand/)

<picture>
  <source media="(max-width: 640px)" srcset="docs/brand/trace-f-cover-compact.svg">
  <img src="docs/brand/trace-f-cover.svg" alt="Feature Trace Map: the Trace F mark next to the source call from confirm_booking() to send_notice().">
</picture>

**If `src/notices.py` changes, what should you review?** The booking example gives three different reasons a feature might show up:

- **Start with `notice-delivery`.** Its [product record](examples/booking/FEATURES.md) names the changed file.
- **Check `confirm-booking` next.** Its [`confirm_booking()` function](examples/booking/src/booking.py#L3-L4) calls `send_notice()` in that file.
- **Keep `reminder-plan` separate.** It links to booking only in the product map. It's still a plan, not another implemented caller.

## Try the map first

**Living Feature Map** keeps product decisions, links between features and their revision history in one Markdown file. Add **Feature Atlas** only when you want to follow those records into code. To try the map alone, run this from the repository root with Python 3.9 or newer. It needs no extra packages.

```sh
python3 examples/demo.py
```

Look for `visit-reminder` under both `@BOOKING` and `@NOTICES` in `incoming`: either link leads back to the planned reminder. The demo prints the map, diagram and history from a temporary project without changing your checkout. [Use a map in your own project](#keep-a-map-in-your-project), or run the map's own tests with `python3 scripts/test_map.py`.

## Trace a feature into code, or start from a file

**Feature Atlas** is optional. [Set it up](feature-atlas/README.md#set-up-a-trusted-tool-checkout) on an Apple Silicon Mac with standard, GIL-enabled CPython 3.14 (not `3.14t`). Then run these commands from this repository's root:

```sh
ATLAS=./feature-atlas/bin/feature-atlas
DEMO=examples/booking

"$ATLAS" trace --root "$DEMO" --feature confirm-booking --scope src \
  --bindings feature-atlas-symbols.json
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src
```

`--scope src` limits code analysis to the example's `src` directory. Atlas reads those files without running them.

- `trace` follows `confirm-booking` from its map record into `src/booking.py`. The [binding](examples/booking/feature-atlas-symbols.json) picks out `confirm_booking()` on line 3. Without it, the record tells you which file to open, not which function implements the feature.
- `impact` starts at the changed file. In the [four fields from this query](docs/booking-impact.json), `direct_features` names notice delivery, `one_hop_features` picks up the booking caller, and `product_dependents` lists the planned reminder. `acceptance_proven` is `false`: the [example sender](examples/booking/src/notices.py) returns `True` without delivering anything.

### Read an offline report

`trace` and `impact` print JSON to standard output (`stdout`) by default. Add `--format html` to print a script-free HTML page instead. For the **file impact** above, in the same shell:

```sh
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src --format html
```

Append `> impact.html` only if you intend to create or overwrite that file. The preview below shows the **feature trace** instead: add `--format html` to the `trace` command above to see it.

![Feature Atlas trace for confirm-booking, showing src/booking.py, its link to notice-delivery and the incoming reminder-plan link](docs/report-preview.png)

### Other review tasks

- **Review a branch:** `impact --diff BASE..HEAD` compares two local commits and looks up changed paths in the **current** graph. Use the Git root and a selected source scope that matches `HEAD`; deleted files have no historical call graph here.
- **Bring test results to a review:** `--test-results` imports a matching report. Atlas doesn't run or certify those tests, even if a row says `passed`.
- **Explore code without a map:** `index` can index a selected scope on its own. Without `--scope`, `search` and `trace` consult only the product map.

Choose only source files or directories you're authorized to inspect. A missing edge doesn't rule out impact. Changing a source file rebuilds the whole selected scope. Atlas is unverified on Intel Macs, Linux and Windows; the [manual CI template](feature-atlas/ci/manual-validation.yml) is inactive. The [Atlas guide](feature-atlas/README.md) covers parser limits, exact-symbol lookups and Mermaid diagrams.

## Keep a map in your project

From the root of this tool repository, save the path to the map CLI:

```sh
MAP_TOOL="$(pwd -P)/scripts/map.py"
```

In the same shell, switch to the **root of the project that owns the map**. Choose one project ID and one Markdown path. For example, with `demo` and `docs/feature-map.md`:

```sh
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
```

`read` doesn't create a file. On an initialized map, `check` validates the map and reports its revision, feature records and reverse links (`incoming`).

<details>
<summary>Designated writer only: initialize a map and record a decision</summary>

Create the parent directory first if needed. Review the `read` result and set `TOKEN` to its exact `token`, not its revision number. With this CLI, use `TOKEN=missing` **only if `read` says the file is missing**. Initializing an existing Markdown file with its current token preserves its prose and baseline diagrams.

```sh
python3 "$MAP_TOOL" init --project demo --map docs/feature-map.md --expect "$TOKEN"
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
```

Set `TOKEN` to the token from that new read. This example records planned release notes for the whole project (`@project`). For a feature-specific decision, link to an existing feature ID or baseline anchor instead.

```sh
python3 "$MAP_TOOL" apply --project demo --map docs/feature-map.md --expect "$TOKEN" <<'JSON'
{"id":"release-notes","title":"Project release notes","links":["@project"],"status":"planned"}
JSON
python3 "$MAP_TOOL" check --project demo --map docs/feature-map.md
```

`apply` replaces the whole record for its ID. Keep links you still want; an identical record adds no revision. A `source` record requires a relative `source` path to a real file. That records what you inspected, not acceptance. Keep secrets and personal data out: earlier values stay in the history.

</details>

Atlas uses the same Markdown format but **different write tokens**. Its `init`, `apply` and `sync` require `--writer-approved --expect TOKEN` with a fresh token from Atlas `read` for that checkout, project and map. Don't pass the native map token or `missing`, even for a new map.

Commit the map alongside the change it describes. Use one writer and reread on conflicts. A lock coordinates writers on one filesystem, not copies on different machines. If copies diverge, keep both and reconcile the records. Don't remove another writer's lock or edit the generated history.

The tools don't watch files, push changes or deploy applications. The examples are synthetic. This repository has no separate open-source license.
