# Waypoint v0.1.0-alpha.6 release notes

## Changes since alpha.5

- **Catch up since a checkpoint.** The read-only `changes` action returns a checkpoint to keep, then lists records appended after it, including corrections to older claims. You keep the checkpoint; Waypoint does not store it. See [Operations](OPERATIONS.md#catch-up-since-a-checkpoint).
- **Discovery for local managed workers.** A selected ordinary local managed worker can also call `guide` with just the mission ID to find leads, challenges and negative observations. `guide` does not list every record. It leaves out facts, assumptions and evidence not marked `negative` (`positive`, or `unknown` by default), unless a later challenge or supersession refers directly to the record. A listed item's `pointers` may still lead to a record that is not listed. An empty guide does not mean an empty mission. This worker can use only `check`, `guide` and `detail`. It still cannot write, reserve, or use `changes`, `page`, `status` or `export`.
- **Compatibility checks.** The [offline suite](README.md#compatibility-checks) also targets Hermes v1.0.7, v1.0.8 and v1.1.1, alongside v0.23.3 and v0.23.6. It does not cover a live gateway, Kanban admission or model calls.
- **Public quickstart.** The [first mission](README.md#first-mission) resolves the lightweight `v0.1.0-alpha.6` tag to a full commit SHA and installs Waypoint disabled, without a GitHub account or token. It stops without installing if the tag is missing or is not lightweight.

## Introduced in alpha.5

- **Reads for local managed workers.** An ordinary local managed worker, including a Kanban worker, can use `check` and exact-ID `detail` after an operator selects a mission for that worker's physical session. Waypoint uses the loaded plugin's frozen, file-backed profile settings, which must explicitly enable session mode. It does not reopen live config or fall back to a profile binding. The worker cannot write even when `check` reports `writable: true`.
- **Public quickstart.** The alpha.5 first mission resolved the lightweight `v0.1.0-alpha.5` tag to a full commit SHA and installed Waypoint disabled, without a GitHub account or token. Its offline compatibility checks used Python 3.14 with Hermes v0.23.3 and v0.23.6. They covered fresh local workers, session isolation and the README walkthrough, not a live gateway, Kanban admission or model calls.

## Known limits

- Safe mode, ignore-user-config, hosted or non-file-backed profiles, and unverifiable local turns or policies do not get this worker access. A new, forked or rotated physical session does not inherit a selection. For an unavailable store, recover the authorized original rather than creating a replacement. See [session recovery](OPERATIONS.md#recover-leave-or-roll-back).
- Use a private store with trusted participants and OS access controls. Actor labels support attribution. Waypoint provides no authentication, hostile-user isolation, tamper evidence or automatic redaction. See [security and reporting](SECURITY.md).
- Mission mutation windows and reservation leases use the host wall clock. Waypoint keeps evidence when a window expires. Store retention and backups are operator-managed.
- Prototype schema-0 stores require their matching reader. See [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).
