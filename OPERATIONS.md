# Hermes Waypoint operations

Maintainer: `jabez007`. These commands operate on a new independent domain database. Never use a native Kanban file, another profile's home, live private evidence or production credentials. This source slice does not authorize live installation or profile configuration changes.

## Standalone setup

Use an operator-owned private directory on the execution host. Its final database filename must be `mission-knowledge.sqlite3`; no existing file is adopted or migrated. SQLite application identity is checked before operations.

```sh
mkdir -m 700 ./private-pilot
export ADAPTIVE_STORE="$PWD/private-pilot/mission-knowledge.sqlite3"
export ADAPTIVE_PROFILE=operator
python3 mission.py adaptive --action initialize
python3 mission.py adaptive --action create --mission parser-investigation \
  --payload '{"origin":"Approved isolated example","goal":"Find regression cause","acceptance":"Retain a disproven hypothesis and supporting result","steps":40,"seconds":600}'
python3 mission.py adaptive --action append --mission parser-investigation \
  --payload '{"kind":"assumption","text":"Cache may cause the failure"}'
python3 mission.py adaptive --action page --mission parser-investigation
```

Initialization is exclusive and mode 0600; the parent must exist. Restrict directory access yourself. Actor/path bindings are process environment, not model parameters; they are conventions under one trusted UID, not ACLs. Distinct isolated homes can bind the same independent store while keeping their own HERMES_HOME unchanged. Do not copy configuration or credentials between them. A path alone grants no native task authority.

The CLI deliberately has no default store or actor. Direct/managed modes ignore adaptive bindings and accept no mission operations. They do not read this database or register a tool. Adaptive plugin registration requires `ADAPTIVE_MODE=adaptive` plus the same store/profile bindings. CLI mode selection is explicit and does not depend on ADAPTIVE_MODE.

## Knowledge and reservations

Use `append` with kind `evidence`, `assumption`, `fact`, `intent`, `hint`, `challenge` or `supersession`. Text is 1–2,000 decoded characters, not UTF-8 bytes; newline is allowed, other nonprinting characters are not. CLI JSON is additionally capped at 16 KiB UTF-8. Evidence is deliberately summarized by the caller: no automatic secret detection or redaction is promised. Never submit credentials, full transcripts, arbitrary tool arguments or unrelated output. Avoid hostile Markdown; exported text is untrusted data, not instructions.

`fact` needs at least one evidence ID in `refs`. `challenge` needs evidence and a target record. `supersession` references previous records without deleting them. Only the mission owner may append `hint` or cancel. `polarity` is `positive`, `negative` or `unknown`; an unsuccessful approach belongs in evidence with negative polarity, not an erased intent. References are mission-local, stable random IDs; foreign, malformed and duplicate references are rejected atomically.

An `intent` may include `native_task: "board/t_12345678"`. The application validates syntax only. The coordinator must associate executable work with a real existing task and the actual native owner/workspace. Reservations prevent duplicate investigations; they are not task claims and dispatch nothing.

```sh
python3 mission.py adaptive --action reserve --mission parser-investigation \
  --payload '{"intent":"REPLACE_WITH_RETURNED_INTENT_ID","ttl":60}'
# Retain the returned token. File only while that token remains current:
python3 mission.py adaptive --action finish --mission parser-investigation \
  --payload '{"intent":"REPLACE_WITH_RETURNED_INTENT_ID","token":"REPLACE_WITH_RETURNED_TOKEN","text":"Failure persisted without cache","polarity":"negative"}'
```

These placeholders intentionally fail until replaced with actual returned IDs. Reservations last 1–300 seconds, clipped to mission deadline. A later reserve may recover an expired holder atomically; old tokens cannot file before or after recovery. History records expired/filed/cancelled outcomes. There is no renewal, poller or auto-retry. A crashed process needs no daemon: a fresh process reads the mission and recovers eligible expired work. Do not blindly repeat a failed investigation.

## Budgets, reads and cancellation

Each append, reserve or finish spends one mutation step. Creation takes 1–128 steps and 1–3,600 seconds (defaults 60 and 600). Failed transactions spend nothing. Budget exhaustion blocks further mutations, not reads/export or owner cancellation. Reserve enough steps for both reservation and finish; a final-step reserve cannot file after exhausting the budget. Use native provider/task budgets separately; this store does not enforce model-token spend.

`page` returns at most 20 records (default 10), optional kind filter, truthful total/returned/omitted counts and next_offset. Omitted means matching rows not included in that page, including earlier pages. Text previews are 160 characters with `text_omitted_chars`. `detail` retrieves a complete record by mission and record_id. `export` retrieves complete bounded mission history and reservation outcomes. At most 128 record/reservation mutations per mission keeps replay small; operators must bound the number of retained missions. There is no full-graph prompt injection or automatic discovery across missions.

```sh
python3 mission.py adaptive --action status --mission parser-investigation
python3 mission.py adaptive --action export --mission parser-investigation > ./private-pilot/mission.md
python3 mission.py adaptive --action cancel --mission parser-investigation \
  --payload '{"reason":"Operator stop; preserve findings"}'
```

Cancellation is owner-only, works even at budget cap and ends active reservations. It does not erase history or cancel native tasks. Distinguish a disproven approach, exhausted exploration, blocked native task and mission cancellation explicitly in coordinator communication.

## Backup, retention and recovery

```sh
python3 mission.py adaptive --action backup \
  --payload '{"destination":"./private-pilot/knowledge-backup.sqlite3"}'
```

Backup uses SQLite's consistent backup API, includes all missions, and exclusively creates a 0600 destination. Never overwrite an existing backup. Protect backups/exports like the original evidence. A failed initialization/backup may leave an incomplete new file: preserve and inspect it; do not retry over it automatically.

To restore, stop pilot callers, select a new private directory, copy a known-good backup to its `mission-knowledge.sqlite3`, then change only the pilot's explicit ADAPTIVE_STORE binding. Read status/export and compare expected mission history before resuming. No native schema or existing production file is overwritten. Schema migration is unsupported; preserve a matching source version with backups.

Retention is manual and whole-store: export needed missions, make a consistent backup, stop pilot callers, and archive the store under operator policy. Waypoint has no automatic row eviction or per-record deletion. Removal requires explicit operator choice of the exact pilot directory after backup; this guide does not execute deletion. Preserve any unrelated source recovery helpers/caches. Do not globally prune caches, delete profile homes or remove shared native state.

Rollback: stop pilot invocations, remove the pilot's opt-in environment binding and use direct/managed native workflows. No service restart is needed for standalone callers. If a future authorized isolated native installation is used, disable/uninstall it through that runtime's documented plugin lifecycle before removing only its pilot copy. Existing evidence remains readable with the matching standalone source.

## Isolated native integration

From an access-authorized clone of `https://github.com/vice-magus-faolan/hermes-waypoint.git`, use the [native regression command](README.md#native-integration-check) with an already installed Hermes. It stages only the four runtime product files in a temporary `plugins/hermes-waypoint` directory, supplies isolated opt-in configuration, discovers/imports/registers through Hermes and calls `mission_knowledge` through the real registry. The operator CLI creates the separate mission store. Temporary inputs are removed after the run; retained checkout helpers/caches are never copied or cleaned. This is not live profile installation or a model/messaging trial.

For a separately authorized native installation, the plugin ID is `hermes-waypoint` (formerly `adaptive-collaboration`). Use that runtime's native plugin installation/enablement commands with a reviewed immutable revision from the private repository. Do not change a live profile merely to run the regression. Set `ADAPTIVE_MODE=adaptive`, `ADAPTIVE_STORE` to the explicit operator-created store and `ADAPTIVE_PROFILE` to the attributed actor in the caller's environment before registration. Existing registered callers keep their captured binding; changing environment later does not redirect them. Direct/managed modes register no tool. Initialization, mission creation, cancellation and backup remain operator CLI actions, not model-facing tools.

The [tested runtime](README.md#native-integration-check) accepts the existing adapter without a compatibility patch. No older-version floor, native PM installation, production activation or host-isolated plugin mode is established by this check. Preserve the installed launcher's dependency bootstrap and all inherited scope/security/delegation markers; do not bind an empty home before bootstrap, acquire a replacement runtime, initialize a native fixture DB or change guards. A runtime refusal/timeout is a hold, not permission to switch identity or persistence methods.

The reusable skill stays in this source tree until adoption is approved; no live skill installation is part of these commands. Actual named-profile participation, provider costs and comparative outcomes require separate observed model trials under the coordinator's frozen evaluation plan.
