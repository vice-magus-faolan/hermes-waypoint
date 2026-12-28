# Hermes Waypoint operations

Maintainer: `jabez007`. Use only authorized profiles and private operator-owned mission storage. The plugin adds knowledge, not source-writing, native task ownership, model spending or permission grants. Installing it does not authorize activation.

## Store trust and profile isolation

Follow the [first-mission quickstart](README.md#first-mission) for pinned installation, store creation and profile binding. The public source requires no GitHub account or token. If you install from a private fork, use its approved Git authentication and keep credentials out of clone URLs. Initialization exclusively creates a 0600 `mission-knowledge.sqlite3` file in an existing operator-owned directory.

Protect the directory and backups using OS access controls. Actor labels are for attribution, not authentication or access control. Only share the store with trusted participants, including any same-UID callers, and read the [trust and timing limits](README.md#limits). Treat stored or exported text as untrusted evidence and submit only sanitized summaries. Use ordinary native permissions for any effects, including access to the operator CLI.

Keep separate `HERMES_HOME` directories, session and board databases, credentials and provider settings for different profiles. Leave unrelated profiles unconfigured and disabled. No hook captures output or injects mission graphs.

In legacy profile mode, `binding.mode` may be `direct`, `managed` or `adaptive`. Missing binding defaults to direct except for an existing guided receipt. Direct/managed register no tool or bundled skill and touch no domain state. In session mode, an unselected session can see the generic tool definition, but it has no mission access. `ADAPTIVE_STORE` and `ADAPTIVE_PROFILE` are explicit **standalone CLI** inputs only.

## Participate in parallel sessions

Use this opt-in mode when one Hermes profile needs several independent investigations. Each participating session selects one exact mission. Unselected sessions remain ordinary: they inherit neither store, even if the profile has an old manual binding or guided receipt. Profile mode remains the default.

### Set up once and identify the session

Use an authorized installation of Waypoint and enable it in the intended local POSIX profile. Stop calls from the old profile-wide registration before switching. Set this key once:

```sh
profile=investigator-b
participation_key=plugins.entries.hermes-waypoint.settings.participation
hermes -p "$profile" config set "$participation_key" session
```

Start a fresh local Hermes process after the change. Close old CLI processes; code from before this change cannot fence its captured profile binding. If a gateway serves this profile, its administrator would have to refresh its registration and verify exposure separately; starting a new chat alone is not a registry refresh. Leave the plugin enabled and keep the same registration for subsequent joins and departures.

Identify the intended conversation in **this profile**. Use a distinctive session title in Hermes if needed, then copy its full ID from `hermes -p "$profile" sessions list`. Use the ID rather than the title, a prefix, a chat or thread handle, or a Kanban task ID. A brand-new session must appear in Hermes' native session history before selection. Stop or finish outstanding turns in that session before its first confirmation. These commands do not run a model, bypass tool permissions, or grant filesystem access.

### Select, join and verify

Set `session_id` to that full ID and `store` to the authorized absolute `mission-knowledge.sqlite3` path. For manual selection, use the exact `mission` ID and your existing authorized `actor` label. Run one of the following commands as a preview and repeat it with `--confirm` only after checking the target:

```sh
# Select a store you already operate or are authorized to use.
hermes -p "$profile" waypoint session select "$session_id" "$mission" --store "$store" --actor "$actor"

# Or join using the owner's exact invitation.
hermes -p "$profile" waypoint session join "$session_id" "$token" --store "$store" --actor "$actor"
```

An owner in session mode can create an invitation using `hermes -p "$profile" waypoint session invite "$session_id" "$record_id"`. Share the token and authorized store path separately. Legacy invitations use the same format and can be joined here. Confirmation cannot replace a different selection in the same session.

If this profile already has a binding or guided receipt, you do not have to clear it. Instead, preview and confirm explicit adoption of the intended mission into its session:

```sh
# Use the saved literal adaptive store and actor, restricted to this exact mission.
hermes -p "$profile" waypoint session adopt "$session_id" --mission "$mission"

# Or use the exact existing guided receipt (no ambiguity if a native binding also exists).
hermes -p "$profile" waypoint session adopt "$session_id" --guided
```

Adoption does not edit native configuration, remove the original receipt, copy a store, or refresh an allowance. Use a different full session ID for a second investigation. Run `hermes -p "$profile" waypoint session continue "$session_id"` and use the printed `check` in the intended session. Also read an exact known record there with `detail`. Continue checks the saved selection; this in-session read checks the actual serving route. A correct mission name alone does not identify the store.

### Recover, leave or roll back

- After interruption, run `waypoint session continue SESSION_ID` and use Hermes to resume that exact session (for local CLI, `hermes -p "$profile" --resume "$session_id"`). A paused or expired mission remains readable but cannot accept writes. No select, continue, compaction or leave changes its grants, deadline, spent steps or reservation history. Only the authorized owner may [continue the mission itself](#suspend-and-explicitly-resume-the-same-mission).
- A new session, fork, or physical ID rotated by compaction does not inherit the receipt. For a stale identity, use the current full ID from native session history and explicitly select the **same** intended store and mission in that session. `continue` on the old ID still shows the reference needed to leave.
- `Hermes session storage unavailable` means Waypoint could not verify the session in this profile's native storage. Check that the profile's session history is accessible, then retry the same command. Do not reselect or replace a mission store to fix a native lookup failure. `continue` still shows the saved leave reference, but prints no mission details or tool calls while it cannot verify the session.
- If the **Waypoint mission store** is unavailable after an interruption, `status` on the authorized original store can recover a hot journal; do not create a replacement. Stop callers before restoring a store. An existing selection refuses a replaced store file even if its mission name matches. After an authorized restore, verify it and select it in a fresh session.
- To leave, take the leave reference printed by `continue` and run `hermes -p "$profile" waypoint session leave "$session_id" "$leave_reference"`. A mismatching reference does not retire a selection. After leave succeeds, later calls in that session cannot access the old mission or be redirected to a new one. A call already admitted can finish before leave returns; leave does not cancel a running turn. Use a fresh session ID if you want to rejoin. Keep the small retired-session markers; do not edit receipt or lock files to force a rebind. Leave does not affect other sessions, native settings or any mission store.
- To roll back to the documented legacy behavior, first stop session-mode callers and explicitly leave any selections you do not want to retain. Unset the one participation setting (`hermes -p "$profile" config unset "$participation_key"`) and refresh only the authorized serving runtime. Existing profile bindings and guided receipts were not migrated or deleted. A fresh legacy registration can again expose its profile-wide binding: do not expect isolation in that mode. Remaining session receipts are dormant, not erased; re-enabling session mode can make still-valid selections usable again.

In session mode, an ordinary local managed worker (including a managed Kanban turn) can use `check`, `guide` and `detail` after an operator selects its exact physical session. Given only the selected mission ID, the worker can call `guide` to find a lead. It passes the item's own `id` to `detail` to read beyond the 160-character preview, even when `pointers` is empty, and passes `pointers` to `detail` for related records (up to four IDs per call). `guide` [does not list every record](#find-evidence-with-the-guide), so this worker may still need exact IDs from the evidence owner. It cannot use `changes`, `page`, `status`, `export` or any write or reservation action. Alpha.5 allows this worker only `check` and `detail`, so there it needs exact record IDs from the evidence owner. Waypoint uses that worker's frozen, file-backed profile settings for the loaded plugin; it does not reopen the live config or use a saved profile binding. The snapshot must explicitly select session mode. Safe mode, ignore-user-config, hosted or non-file-backed profiles, and workers whose local turn or policy cannot be verified do not get this access. Operator commands still use the local saved settings. A `check` result of `writable: true` describes the mission's state, not permission for a frozen worker to write.

The offline compatibility suite targets unmodified Hermes v0.23.3, v0.23.6, v1.0.7, v1.0.8 and v1.1.1, including fresh processes with those releases' native managed-worker policy bound before runtime imports. It does not start a live gateway, admit a Kanban claim, call a model, or exercise a hosted profile. Waypoint reads the policy's ignore-user-config bit through a private, process-checked Hermes reader, because v0.23.3, v0.23.6 and v1.0.7 expose it no other way. Waypoint refuses this worker access if it cannot verify that policy; other releases are not covered by this compatibility claim.

Waypoint uses the native physical session ID and verifies its conversation metadata and local persisted session row; missing or conflicting context is rejected, never substituted with a saved profile binding. Tool definitions are shared across the profile and do not reveal the selected mission IDs. Private receipts detect malformed, altered or misplaced content, but same-UID callers with access to the profile and stores remain trusted. See [Security](SECURITY.md#trust-model).

## Find evidence with the guide

In a selected mission, call `mission_knowledge(action="guide", mission="MISSION_ID")`. Each item shows at most 160 characters of its text. To read the full record, pass the item's own `id` to `detail`, even when `pointers` is empty. Pass `pointers` to `detail` for related records, at most four IDs per call. Use `next_offset` when results are omitted. The guide is read-only and remains available on stopped missions; it does not assign or reserve work.

The guide does not list every record. It leaves out facts, assumptions and evidence not marked `negative`, unless a later challenge or supersession refers directly to the record. Evidence not marked `negative` includes both `positive` evidence and `unknown`, the default when `polarity` is omitted. A record that is not listed may still be reachable: for example, a listed intent's `pointers` can include evidence that refers to it. An empty guide does not mean an empty mission; use `page` to browse all records where it is available.

Corrections are links, not verdicts, and negative observations apply to the method tested. Coordinate with the holder of an active intent.

## Catch up since a checkpoint

Added in alpha.6, `changes` lets a returning investigator see what was recorded since they last looked. Managed workers with frozen settings cannot use it.

1. Call `mission_knowledge(action="changes", mission="MISSION_ID")` without `since`. It lists no changes and returns a `checkpoint`: the newest record's ID, or `start` if the mission has no records. `recorded` says how many records already exist. Browse those with `page`, or use `guide` for leads.
2. Keep the checkpoint yourself, for example in your handoff notes. Waypoint does not store it or note that you read anything.
3. In a later session with authorized access to the same mission, call `mission_knowledge(action="changes", mission="MISSION_ID", since="CHECKPOINT")`. While `remaining` is above 0, call again with the newly returned `checkpoint`. If nothing was added, `changes` is empty and the checkpoint stays the same.

You can also use the ID of the last record you read in append order as `since`, or `start` to list the whole mission. `limit` is 1 to 20 (default 20).

Changes are listed oldest first in append order, so records added while you page appear on later pages without gaps or repeats. Each item has a 160-character preview, its `kind`, and these pointers for `detail`:

- `refs`: the records it refers to, each with its `kind`. `before_checkpoint: true` marks a record at or before the `since` you sent, so a challenge or supersession of a claim you had already seen stands out.
- `correction_links`: later challenges and supersessions of this item, as in `page` and `detail`.

A challenge is a competing claim, not a verdict. Negative evidence rules out only the method actually tested.

`current_leads` is a separate snapshot taken at `as_of`, not a list of changes. It shows up to five intents with their readiness, whether they are old or new. Intents with no filed attempt or linked evidence come first, oldest first. Waypoint has no "resolved" state for an intent, so inspect the evidence before treating one as open. Use `guide` for omitted leads and unresolved challenges.

**Not tracked as changes:** reservations and their expiry, pause, resume, cancellation, grants, spent steps and session selections. Use `status`, `export` and intent readiness for those. A challenge whose `refs` omit the claim it disputes cannot be linked to that claim.

A checkpoint is a position, not a credential. It grants no access, and an unselected session holding one is still refused. A malformed ID, an unknown ID and an ID from another mission get the same error. After restoring an older backup, a checkpoint recorded after that backup is refused too. Use an earlier known ID or `start`.

## Guided participation in a fresh local session

These are the legacy profile-mode commands, including for releases without session participation. In session mode, use `waypoint session` instead.

Install and enable Waypoint separately with native Hermes in each authorized profile. The owner's profile needs a literal saved adaptive binding whose actor owns the mission. The recipient needs an enabled profile with an unset or empty binding. Existing direct, managed, and adaptive settings take precedence over a guided selection.

The owner appends a sanitized finding and uses its returned record ID:

```sh
hermes -p investigator-a waypoint invite parser-investigation RETURNED_RECORD_ID
```

Share the returned token and separately tell the recipient which shared filesystem store to select. The token contains exact mission and record IDs and a fingerprint of the canonical absolute store path. It carries no credential, signature, actor, or usable path. This flow assumes a same-host shared filesystem and existing OS access for trusted participants.

```sh
hermes -p investigator-b waypoint join "$token" --store "$store" --actor investigator-b
hermes -p investigator-b waypoint join "$token" --store "$store" --actor investigator-b --confirm
hermes -p investigator-b waypoint continue
```

Set `token` to the invitation and `store` to the authorized absolute path. Use your own actor label. The first join previews the exact selection. Confirm only after checking it. Confirmation repeats validation and saves a private receipt in the selected Hermes profile. A different saved selection or any explicit binding blocks join. A fingerprint mismatch means the selected path differs. An unavailable store could not be opened as a supported database without recovery. A missing or stale target means the exact mission or record was absent from the readable store.

Start a fresh local session in the same profile (`hermes -p investigator-b`), then request the `check` and `detail` calls printed by `continue`. A paused mission keeps the invited evidence readable. Joining provides no mutation allowance or grant. A loaded guided handler refuses further calls if its selection changes, becomes unverified, or loses the exact record that identifies the invitation. Use `continue` and a fresh local session to verify the current selection.

Stop participating sessions before leaving. Leave removes only the receipt matching the supplied token, even if a newer native binding is present. Native config and enablement stay as saved. Leave cannot cancel work already in flight.

```sh
hermes -p investigator-b waypoint leave "$token"
```

The guided commands operate on a local POSIX file-backed profile and start no model turns or gateway refreshes. For manually bound serving sessions, follow the runtime-specific verification below.

<a name="check-join-or-leave-a-mission"></a>

## Manually bind, check or leave a mission

Ask the inviter for the exact mission ID, absolute store path, mission owner, intended profile, and an exact peer record ID if one exists. In the example below, `investigator-a` and `investigator-b` share `parser-investigation`, owned by the standalone operator `operator`. Confirm that your profile is authorized to participate and can access the store before binding. Use your own actor label.

Inspect the intended profile with stock Hermes. `plugins list` shows whether Waypoint is installed and enabled. `plugins show` describes the installed plugin. The config query reads the saved binding for the selected profile. Tool exposure is a separate observation in the session you intend to use.

```sh
profile=investigator-b
binding_key=plugins.entries.hermes-waypoint.settings.binding
hermes -p "$profile" plugins list
hermes -p "$profile" plugins show hermes-waypoint
hermes -p "$profile" config get "$binding_key" --json
```

If Waypoint is absent, use the [pinned install](README.md#1-install-disabled-in-one-profile) in this profile with the same immutable revision as the other participants. If a binding is already saved, stop before replacing it. Keep an identical authorized binding, use a separate authorized profile, or explicitly arrange the switch and retain the prior binding and enablement for restoration. An unset key or `{}` is expected for an unused profile. Investigate other config errors before writing.

For an unused or explicitly cleared profile, replace the synthetic path and actor below with the authorized values. Python encodes the path and actor as JSON so spaces and quotes in the path survive.

```sh
store="/srv/waypoint/parser's trial/mission-knowledge.sqlite3"
actor=investigator-b
binding=$(python3 -c 'import json, sys; print(json.dumps(dict(mode="adaptive", store=sys.argv[1], actor=sys.argv[2])))' "$store" "$actor")
hermes -p "$profile" config set "$binding_key" "$binding"
```

If `plugins list` shows Waypoint is disabled, run `hermes -p "$profile" plugins enable hermes-waypoint --no-allow-tool-override`.

### Verify in the serving session

In the intended session, ask Hermes to call `mission_knowledge(action="check", mission="parser-investigation")` and inspect the actual tool result. An enabled profile exposes the tool through an adaptive binding or a verified guided receipt. If installation and the saved adaptive binding look correct but the tool is absent, check the platform's selection with `hermes -p "$profile" tools list --platform cli` (replace `cli` with your platform). That checks a fresh process, not the running gateway or chat.

| Check state | What to do |
| --- | --- |
| `readable` | The check read the exact mission's metadata. `writable` reflects the mission's window, budget and pause/cancel state, not OS access or permission to act. When false, use `reason` to decide whether to keep reading or ask the owner about continuation. Use `detail` to verify and read an exact finding. |
| `mission missing` | The checked binding matched and the store did not contain that exact mission. Verify the invitation with its owner. |
| `store missing` | The checked binding matched, but no store exists at the configured path. Recheck the path and the invitation; do not initialize a replacement. |
| `store unavailable` | The checked binding matched, but the store could not be read as a supported Waypoint store. Have the operator check filesystem access and store format. |
| `binding mismatch` | The loaded binding differs from this profile's literal saved adaptive binding. Neither store was queried. If you just changed that binding, stop old callers and refresh the intended runtime. If a fresh registration still differs, ask the profile administrator to check configuration overrides. |
| `binding unverified` | No comparable adaptive binding was available to check. Check the saved settings separately. Causes include missing, malformed, nonadaptive, legacy or variable-based bindings; frozen or non-local configuration; and Hermes builds missing the configuration diagnostic helpers. |

Check returns no binding values or mission contents. It does not attempt SQLite recovery. If a trusted store is temporarily unavailable after an interruption, ordinary `status` can recover a pending journal. Already-loaded handlers can still use their captured settings. Actual writes apply their own mutation and reservation checks.

If `check` is unavailable or unverified, try `mission_knowledge(action="status", mission="parser-investigation")` in the intended session and compare with [standalone status](#standalone-operator-commands) using the invitation's store and the same mission ID. An `unknown mission` reply alone does not mean a stale binding. A successful standalone check confirms the target in the operator-selected store, not in the serving session. If both sides know the same mission ID, also compare a known exact record ID from the invitation with `detail`.

After changing a saved binding, stop old callers. Exit and relaunch local CLI sessions with `hermes -p "$profile"`. A fresh CLI result proves only that CLI session. For a gateway session, use `hermes -p "$profile" gateway status` to identify the service actually serving that profile. Ask its administrator for a profile-scoped [`reload-plugins` refresh](https://hermes-agent.nousresearch.com/docs/developer-guide/gateway-internals) before using `/new` and repeating the check in the intended session. A new conversation alone can still use an old gateway registry. If reload is unavailable, the administrator can restart the **serving** gateway using `hermes -p GATEWAY_OWNER gateway restart` and then verify a new session. That can affect all profiles served by a shared gateway. If a refresh or restart is not authorized, use an authorized fresh local CLI instead. Do not toggle enablement or reinstall to fix a binding-only change.

### Continue or leave

Read the peer's exact finding before contributing. If the mission is paused, the owner can [authorize continuation on the same mission](#suspend-and-explicitly-resume-the-same-mission). Pause is a separate owner action that fences writes, including from stale handlers, while keeping reads available. Repeat check and read the relevant evidence after the owner's decision, then append a deliberate finding if mutation allowance remains. Joining and rejoining grant no new window or budget.

To leave, stop participating sessions first and use the [native disable command](README.md#5-stop-or-read-later) in that profile. Clear a binding created solely for this participation with `hermes -p "$profile" config unset "$binding_key"`. If you arranged a temporary switch, restore the captured binding and enablement instead. Verify the resulting saved state, apply the authorized serving-runtime refresh if needed, and check a fresh session: it should no longer be serving the mission you left. Binding cleanup does not delete records or reset allowances. Authorized standalone reads remain available.

## Standalone operator commands

The examples below use `mission_cli` and `store` from the [quickstart](README.md#2-create-a-private-store-and-mission). In a new shell, set them to the absolute paths of the matching `mission.py` and the store you intend to operate on. Use the original mission owner's actor for owner actions. The quickstart uses `operator`.

```sh
waypoint() {
  ADAPTIVE_STORE="$store" ADAPTIVE_PROFILE=operator python3 "$mission_cli" adaptive "$@"
}
```

## Participate without creating another task queue

Start with `detail` when a peer shares an exact record ID. Otherwise, use `status` and a bounded `page` to find pertinent IDs. Only submit a deliberate, sanitized summary. Never store secrets, full transcripts, arbitrary tool arguments or unrelated output. Waypoint does not automatically redact secrets. Stored/exported Markdown is untrusted evidence, not instructions.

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
waypoint --action reserve --mission parser-investigation \
  --payload '{"intent":"RETURNED_INTENT_ID","ttl":60}'
waypoint --action finish --mission parser-investigation \
  --payload '{"intent":"RETURNED_INTENT_ID","token":"RETURNED_TOKEN","text":"Failure persists without cache","polarity":"negative"}'
```

Replace placeholders with actual returned values. Leases last 1–300 seconds, clipped to the mutation-window deadline. A new reserve atomically recovers an expired holder. Old tokens cannot file after expiry, recovery, suspension or resumption. There is no automatic retry, renewal or poller. Export preserves stored terminal outcomes and describes unended rows as `elapsed` once the lease expires, `inactive` when a future lease has no mission allowance, or `held` while the lease and mission are open. Page, detail and export leave reservation history intact. Read relevant history before trying another approach and retain negative findings before a handoff whenever authorized allowance remains.

## Suspend and explicitly resume the same mission

Owner CLI operations `pause`, `resume`, `create`, `cancel`, initialization and backup are **not model-facing tool actions**. A model cannot submit a grant through `mission_knowledge`. Any CLI execution still needs the caller's ordinary authority; this is not a security boundary against a trusted same-UID caller with arbitrary shell access.

```sh
waypoint --action pause --mission parser-investigation \
  --payload '{"reason":"Wait for an approved continuation window"}'
waypoint --action status --mission parser-investigation
waypoint --action export --mission parser-investigation
# Only after a fresh legitimate owner/operator decision:
waypoint --action resume --mission parser-investigation \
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

See [Continue or leave](#continue-or-leave) to deactivate a profile without deleting the store.

To read after deactivation, use the [standalone CLI](#standalone-operator-commands) with the original store path.

```sh
waypoint --action status --mission parser-investigation
waypoint --action export --mission parser-investigation
```

- Missing tool or unknown mission: see [Verify in the serving session](#verify-in-the-serving-session). Global environment variables do not set plugin bindings.
- Registration error: check the absolute dedicated store path and valid lowercase actor label. Registration does not initialize a store.
- `mission paused`, `time budget exhausted` or `step budget exhausted`: retain findings, read status and seek a legitimate owner decision. Do not create a replacement mission to evade a cap.
- `stale or foreign reservation`: reread current state; recover only an eligible intent using a fresh token.
- Unknown/cross-mission references: use IDs from that mission, never weaken isolation.
- Foreign/unsupported store: stop; never rename a native database to get it accepted. See recovery below.
- SQLite lock timeout: a competing writer may have held the transaction for over five seconds. Reread before any bounded, permitted retry; a timeout is not proof of success.

## Backup, version-pinned recovery and rollback

```sh
waypoint --action backup \
  --payload '{"destination":"./private-mission/knowledge-backup.sqlite3"}'
```

Backup uses SQLite's consistent backup API for the whole store and exclusively creates a 0600 destination. It includes all missions, evidence, counters and grant/reservation histories. Protect it like the original. Failed initialization/backup may leave an incomplete new file; preserve and inspect it rather than overwriting automatically.

Alpha creates **schema 2** and checks application identity and schema version before any transaction. Prototype stores (schema 0) cannot migrate in place. Preserve the original. For schema 0 only, use standalone `status`, `export` and `backup` from `20b7d5e0d98e62254fb7e80628b19725e7526b20` on a separately authorized recovery copy. Do not use the prototype reader on a live store or point Waypoint at a native Hermes database.

For an alpha restore, stop all participating callers, choose a new private directory, copy a known-good schema-2 backup to `mission-knowledge.sqlite3`, then point each authorized profile at that restored path. Verify status, counters, history and origin before separately authorizing continuation. No native/profile database is overwritten.

To roll back, stop participating sessions, disable the plugin in each participating profile and return to direct or managed native workflows. Retain the matching alpha source and store backups for later reads and exports.

## Publish a release tag

For the authorized publisher. The README install block resolves the release tag each time someone installs, so the tag must point to the right commit when it is first created and never move.

1. After the release change merges, record the full merge commit SHA on `main` and wait for the `Tests` run for that push to pass. A pull request run tests a proposed merge result, not this commit.
2. Confirm that the tag does not exist and that repository rules block updates and deletions of version tags.
3. Create a lightweight tag directly at the recorded SHA. The install block refuses annotated tags.
4. In Bash, check that the public tag is one lightweight row equal to the recorded SHA. Publish the prerelease only if this prints `Tag check passed`. On failure it prints `Tag check failed` and returns a nonzero status.

   ```sh
   release_sha=REPLACE_WITH_CHECKED_MAIN_SHA
   release_url=https://github.com/vice-magus-faolan/hermes-waypoint.git
   release_ref=refs/tags/v0.1.0-alpha.6
   if ! release_row=$(git ls-remote --exit-code "$release_url" "$release_ref" "${release_ref}^{}"); then
     printf 'Tag check failed: could not find %s at %s. Do not publish.\n' "$release_ref" "$release_url" >&2
     false
   elif [[ $release_row != "$release_sha"$'\t'"$release_ref" ]]; then
     printf 'Tag check failed: expected one lightweight tag at %s. Do not publish. Found:\n%s\n' "$release_sha" "$release_row" >&2
     false
   else
     printf 'Tag check passed: %s is one lightweight tag at %s.\n' "$release_ref" "$release_sha"
   fi
   ```

5. Run the unmodified README install block over public HTTPS in a disposable profile without GitHub credentials. Check that the installed Git HEAD equals the recorded SHA and that Waypoint is disabled.

If the tag points to the wrong commit, stop and publish a new version instead of moving it. Publishing a release does not authorize installing or enabling it in anyone's profile.
