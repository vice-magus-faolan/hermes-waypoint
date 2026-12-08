# Waypoint 0.1.0-alpha.3 release notes

## Changes since alpha.2

- **Diagnose the serving session.** `mission_knowledge(action="check", mission="…")` compares the loaded adaptive binding with the saved profile settings. It distinguishes a mismatch or an unverifiable binding from a missing or unavailable store, a missing mission, or a readable mission that may not accept writes. It exposes no binding values or mission contents and does not attempt SQLite recovery.
- **Join, continue and leave.** The [operator guide](OPERATIONS.md#check-join-or-leave-a-mission) explains how to confirm an invitation in the intended session, read a peer's exact finding, continue only with the owner's authorization, and leave without deleting evidence. Joining or leaving does not reset the mission's mutation allowance.
- **Public quickstart.** The [first mission](README.md#first-mission) resolves the lightweight `v0.1.0-alpha.3` tag to a full commit SHA and installs Waypoint disabled, without a GitHub account or token. The [offline compatibility checks](README.md#compatibility-checks) use Python 3.14 with Hermes v0.23.3 and v0.23.6; they do not exercise a live gateway or model.

## Known limits

- Use a private store with trusted participants and OS access controls. Actor labels support attribution. Waypoint provides no authentication, hostile-user isolation, tamper evidence or automatic redaction. See [security and reporting](SECURITY.md).
- Mission mutation windows and reservation leases use the host wall clock. Waypoint keeps evidence when a window expires. Store retention and backups are operator-managed.
- Prototype schema-0 stores require their matching reader. See [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).
