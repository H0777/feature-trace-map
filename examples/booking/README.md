# Synthetic booking demo
A three-feature product map and two Python source files. No accounts, user data or notification service are involved. You do not need to run the source files.

After [setting up Feature Atlas](../../feature-atlas/README.md), run from the repository root:

```sh
feature-atlas/bin/feature-atlas trace --root examples/booking --feature confirm-booking --scope src
feature-atlas/bin/feature-atlas impact --root examples/booking --file src/notices.py --scope src
feature-atlas/bin/feature-atlas trace --root examples/booking --feature confirm-booking --scope src --bindings feature-atlas-symbols.json
```

| If `src/notices.py` changes… | Why it appears |
| --- | --- |
| `notice-delivery` | Its product record names that file. |
| `confirm-booking` | `confirm_booking()` calls `send_notice()` in that file. |
| `reminder-plan` | A planned product record links to booking; it has no implementation evidence. |

The read-only commands leave [FEATURES.md](FEATURES.md) unchanged. The graph does not establish that a notification is delivered.
The optional [symbol sidecar](feature-atlas-symbols.json) points to one exact declaration; it does not change the product map or prove the booking flow succeeded.
