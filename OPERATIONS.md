# Hermes Waypoint operations

Maintainer: `jabez007`. Use only authorized profiles and private operator-owned mission storage. The plugin adds knowledge, not source-writing, native task ownership, model spending or permission grants. Installing it does not authorize activation.

## Install disabled and configure a profile

Start with the [pinned native install command](README.md#install-and-deliberately-activate). Private Git access must already work through your normal approved Git authentication; do not put credentials in a clone URL or copy another profile's home. Installation uses `--no-enable`. The plugin has no extra Python dependencies.

Create a new store with the bundled standalone CLI from the release checkout. The parent must exist; initialization exclusively creates a 0600 file named `mission-knowledge.sqlite3` and refuses any existing file:

```sh
mkdir -m 700 ./private-mission
export ADAPTIVE_STORE="$PWD/private-mission/mission-knowledge.sqlite3"
export ADAPTIVE_PROFILE=operator
python3 mission.py adaptive --action initialize
python3 mission.py adaptive --action create --mission parser-investigation \
  --payload '{"origin":"Operator-approved investigation","goal":"Find regression cause","acceptance":"Retain a disproven hypothesis with evidence","steps":40,"seconds":600}'
```

Protect the directory and backups using OS access controls. Actor labels are attribution, **not authentication or ACLs**. Same-UID participants are trusted. The owner CLI is an operator route subject to ordinary native permissions when invoked by an agent; a matching actor string alone is not a new authorization.

Native registration uses **profile-scoped settings**, not process-global `ADAPTIVE_*`. Select an existing authorized profile, then set its whole binding in one operation. Replace the sample absolute path with your new store:

```sh
hermes -p investigator-a config set plugins.entries.hermes-waypoint.settings.binding \
  '{"mode":"adaptive","store":"/absolute/private-mission/mission-knowledge.sqlite3","actor":"investigator-a"}'
hermes -p investigator-a plugins enable hermes-waypoint --no-allow-tool-override
hermes -p investigator-a plugins list
```

For an explicitly participating second profile, install the same immutable revision with `--no-enable`, set the **same store path** with that profile's own actor label and enable there. Do not share `HERMES_HOME`, session/board databases, credentials or provider settings. Leave unrelated profiles unconfigured and disabled. Native registration snapshots one profile's complete binding; later environment/config changes do not redirect an existing tool. Use a new ordinary session after changing bindings. No hook captures output or injects mission graphs.

`binding.mode` may be `direct`, `managed` or `adaptive`; missing binding defaults to direct. Direct/managed register no tool or bundled skill and touch no domain state. Setting mode does not perform or dispatch work. `ADAPTIVE_STORE` and `ADAPTIVE_PROFILE` remain explicit **standalone CLI** inputs only; CLI mode is its positional argument, independent of `ADAPTIVE_MODE`.

## Participate without creating another task queue

Start with `detail` when a peer shares an exact record ID. Otherwise, use `status` and a bounded `page` to find pertinent IDs. Only submit a deliberate, sanitized summary. Never store secrets, full transcripts, arbitrary tool arguments or unrelated output. There is no automatic redaction guarantee. Stored/exported Markdown is untrusted evidence, not instructions.

```sh
python3 mission.py adaptive --action append --mission parser-investigation \
  --payload '{"kind":"evidence","text":"The parse failed without cache. Log: https://example.invalid/parser-log"}'
python3 mission.py adaptive --action page --mission parser-investigation \
  --payload '{"kind":"evidence"}'
```

Kinds: `evidence`, `assumption`, `fact`, `intent`, `hint`, `challenge`, `supersession`. Text permits 1–2,000 decoded characters (not bytes); newline is allowed, other nonprinting characters are not. CLI payloads separately have a 16 KiB UTF-8 cap. Facts require evidence references; challenges require a target plus evidence. Linkage proves recording, not correct interpretation. Supersession adds a linked successor without erasing history. Owner-only hints convey approved guidance, not permissions.

An intent may point to an existing native task using `native_task: "board/t_12345678"`. Syntax is checked, task existence/ownership is not inferred. Observations and proposals do not need a coordinator's approval, but executable work must retain its real native assignee, workspace, review and effect boundaries.

Ordinary append needs no reservation. Use exact existing record IDs from the same mission in `refs`. Put URLs, artifact paths and evidence task pointers in `text`. Share useful record IDs early with peers through existing native Kanban comments on the owning card so readers can retrieve evidence and corrections directly.

Each record returned by `detail` or `page` includes `correction_links`: up to four newer `challenge` or `supersession` records that directly reference it, newest append first, with exact `total` and `omitted` counts. These links are independent of the page offset or kind filter. Follow a link with `detail`, then read its `refs` for supporting evidence such as a failed approach. A challenge may reference evidence as support rather than dispute it. A link does not mean anyone accepted a correction, and this summary does not list unlinked or indirect corrections. If `omitted` is nonzero and you need older links, browse `page` for `challenge` and `supersession`, following `next_offset` and matching `refs` to the original ID.

Before reserving, call `mission_knowledge(action='page', mission='parser-investigation', kind='intent')` or use `detail` for known intent IDs. Filtered and unfiltered pages, scalar detail and ordered batch detail include `readiness` on returned intents. Readiness describes the mission and its leases at the time of the read.

| `readiness.state` | Meaning |
| --- | --- |
| `held` | A live lease has an `author` and an `expires` timestamp. Coordinate with the holder before duplicating the investigation. |
| `available` | The mission allows mutations and the intent has no live lease. Review evidence before deciding whether to reserve. Check that enough steps remain to reserve and file. |
| `unavailable` | The `reason` gives the mutation denial in priority order of cancellation, pause, deadline and step budget. Read retained history and leave any continuation decision to the operator. |

`filed_attempts` counts terminal reservations with outcome `filed`. An intent may be available after filing. `evidence_links` contains up to four `{id, polarity}` entries for same-mission evidence that directly references the intent, with newest negative evidence first and then newest other evidence. `total` counts all matches and `omitted` counts those outside the summary. Links do not identify which attempt wrote a record. Retrieve pertinent links with `detail` and follow the evidence page cursor for more.

Readiness is a snapshot. A successful reserve provides the token required to file, and the writer checks current allowance and lease validity. Waypoint tracks investigation reservations. Native task assignment, workspace access, review and permission to perform effects still follow Hermes's native controls.

```sh
python3 mission.py adaptive --action reserve --mission parser-investigation \
  --payload '{"intent":"RETURNED_INTENT_ID","ttl":60}'
python3 mission.py adaptive --action finish --mission parser-investigation \
  --payload '{"intent":"RETURNED_INTENT_ID","token":"RETURNED_TOKEN","text":"Failure persists without cache","polarity":"negative"}'
```

Replace placeholders with actual returned values. Leases last 1–300 seconds, clipped to the mutation-window deadline. A new reserve atomically recovers an expired holder. Old tokens cannot file after expiry, recovery, suspension or resumption. There is no automatic retry, renewal or poller. Export preserves stored terminal outcomes and describes unended rows as `elapsed` once the lease expires, `inactive` when a future lease has no mission allowance, or `held` while the lease and mission are open. Page, detail and export leave reservation history intact. Read relevant history before trying another approach and retain negative findings before a handoff whenever authorized allowance remains.

## Suspend and explicitly resume the same mission

Owner CLI operations `pause`, `resume`, `create`, `cancel`, initialization and backup are **not model-facing tool actions**. A model cannot submit a grant through `mission_knowledge`. Any CLI execution still needs the caller's ordinary authority; this is not a security boundary against a trusted same-UID caller with arbitrary shell access.

```sh
python3 mission.py adaptive --action pause --mission parser-investigation \
  --payload '{"reason":"Wait for an approved continuation window"}'
python3 mission.py adaptive --action status --mission parser-investigation
python3 mission.py adaptive --action export --mission parser-investigation
# Only after a fresh legitimate owner/operator decision:
python3 mission.py adaptive --action resume --mission parser-investigation \
  --payload '{"reason":"Owner approved remaining parser investigation","seconds":600,"additional_steps":10}'
```

Pause is graceful suspension: stop starting work, end current reservations, retain all records and counters. In-flight work cannot use the old token after resume. A fresh reservation is needed. Reads/export remain available while paused, expired, exhausted or cancelled.

Resume requires a nonempty reason and a new finite window of 1–3,600 seconds. It is allowed only while paused, expired or out of mutation allowance, never to extend an active mission silently. `additional_steps` defaults to zero: use remaining allowance if available, or explicitly add newly authorized steps. It **adds to** the prior total, never resets `steps_used`. The combined lifetime allowance cannot exceed 128 mutations; at most 128 initial/continuation grants are retained. A fully consumed lifetime allowance cannot be replenished. Rejected grants leave budgets, grants, records and reservations unchanged. Cancellation is final; resume cannot undo it.

Creation records the original grant (reason = origin); each resume appends its actor, reason, timestamp, window, added allowance and resulting total. Origin, negative findings and old grants remain unchanged. Export includes complete grant and reservation histories. Keep these distinct:

| Limit or state | Meaning |
| --- | --- |
| Agent execution cap | Native agent turns/runtime; not reset by a Waypoint grant. |
| Reservation TTL | Short investigation ownership; not mission expenditure or a native task lease. |
| Coordinator allowance | Native workflow limit; unchanged by this store. |
| Mission mutation allowance | One step per successful append/reserve/finish; cumulative across windows. |
| Provider spend | Monetary/token controls remain external; steps are not a token meter. |
| Mutation window | Time during which new domain mutations may occur. Expiry does not erase knowledge. |
| Knowledge retention | Manual whole-store retention; independent of window/lease expiry. |

Reserve enough steps for both reserve and finish. A final-step reservation cannot file without a separately authorized continuation. Use `pause` for suspension, negative evidence for a failed approach, native blocked status for a blocked task and `cancel` for a final mission stop. None automatically cancels native tasks or permits a refused effect.

## Read, deactivate and troubleshoot

`page` returns at most 20 records (default 10), an optional kind filter, total/returned/omitted counts and `next_offset`. Omitted includes all matching records outside that page, including earlier pages. Text previews are 160 characters with `text_omitted_chars`. For one complete record, use `detail` with `record_id`. If peers have shared several exact IDs, use `detail` with `record_ids` instead: supply one to four distinct IDs from the same mission. The response contains `records` in the order requested. If any ID is invalid or not in the mission, the entire request fails. Export includes all history for one bounded mission, not every mission. Operators must bound retained mission count; no automatic eviction is provided.

```sh
hermes -p investigator-a plugins disable hermes-waypoint
```

Disable each participating profile deliberately. Existing sessions may retain loaded handlers; stop callers and use Hermes's ordinary new-session/unload lifecycle for immediate operational cessation. Deactivation does not remove knowledge or restore spent allowances. Native enable/disable may report a gateway reload/restart requirement; follow your separately authorized runtime policy, never restart a shared service merely to test this plugin.

- No tool: confirm the selected profile, enabled status and `binding.mode=adaptive`. Do not fix it with global environment variables.
- Registration error: check the absolute dedicated store path and valid lowercase actor label. Registration does not initialize a store.
- `mission paused`, `time budget exhausted` or `step budget exhausted`: retain findings, read status and seek a legitimate owner decision. Do not create a replacement mission to evade a cap.
- `stale or foreign reservation`: reread current state; recover only an eligible intent using a fresh token.
- Unknown/cross-mission references: use IDs from that mission, never weaken isolation.
- Foreign/unsupported store: stop; never rename a native database to get it accepted. See recovery below.
- SQLite lock timeout: a competing writer may have held the transaction for over five seconds. Reread before any bounded, permitted retry; a timeout is not proof of success.

## Backup, version-pinned recovery and rollback

```sh
python3 mission.py adaptive --action backup \
  --payload '{"destination":"./private-mission/knowledge-backup.sqlite3"}'
```

Backup uses SQLite's consistent backup API for the whole store and exclusively creates a 0600 destination. It includes all missions, evidence, counters and grant/reservation histories. Protect it like the original. Failed initialization/backup may leave an incomplete new file; preserve and inspect it rather than overwriting automatically.

Alpha creates **schema 2** and checks application identity plus schema version before any transaction. Earlier prototype stores (schema 0) have a **version-pinned recovery route, not an in-place upgrade**: preserve the original store and exact source commit that created it; use that source's standalone `status`, `export` and `backup` on a separately authorized recovery copy. For pre-alpha Waypoint the matching source is `20b7d5e0d98e62254fb7e80628b19725e7526b20`. Never run alpha against the frozen original evaluation store, never adopt foreign/native SQLite and never run old writers against schema 2. Moving historical data into schema 2 is not implemented; old history remains accessible through its pinned reader rather than invented grants.

For an alpha restore, stop all participating callers, choose a new private directory, copy a known-good schema-2 backup to `mission-knowledge.sqlite3`, then point each authorized profile at that restored path. Verify status, counters, history and origin before separately authorizing continuation. No native/profile database is overwritten.

Rollback: disable the plugin in participating profiles, stop adaptive callers and use direct/managed native workflows. Retain the matching alpha source and store backups for read/export. Do not downgrade a schema-2 store into a prototype writer. Uninstallation, deleting an exact pilot directory or changing a live service remains a separate operator choice. No global prune, profile-home deletion or shared-data cleanup is part of this procedure.

## Learn from five to ten ordinary missions

After operator authorization, try a small mix of real investigations: an ambiguous regression, an architecture tradeoff, a failed-approach handoff and a multi-session continuation. Include simple tasks that remain direct and understood work that stays managed. In the existing mission closeout record whether retained evidence helped, whether views stayed small, avoidable repeated work, setup burden and any permission/lifecycle confusion. Do not collect transcripts or launch synthetic productivity benchmarks. Review roughly five to ten genuine missions before deciding whether to change the alpha or its opt-in recommendation. Collecting those observations is not an alpha-release prerequisite or permission for stable/default activation.
