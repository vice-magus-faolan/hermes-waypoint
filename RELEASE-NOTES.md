# Waypoint 0.1.0-alpha.4 release notes

## Changes since alpha.3

- **Evidence links and readiness.** Page and exact detail expose bounded correction links and current intent readiness, helping readers follow challenges, supersessions and linked observations without treating links as verdicts.
- **Independent sessions.** Opt-in [session participation](OPERATIONS.md#participate-in-parallel-sessions) selects a mission for each physical session; unselected sessions do not inherit a binding. Existing profile mode remains the default.
- **Investigation guide.** The read-only [guide](README.md#find-what-to-investigate) surfaces leads, challenges, scoped negative observations and held work with followable pointers. It does not assign or reserve work.
- **Public quickstart.** The [first mission](README.md#first-mission) resolves the lightweight `v0.1.0-alpha.4` tag to a full commit SHA and installs Waypoint disabled, without a GitHub account or token. The [offline compatibility checks](README.md#compatibility-checks) use Python 3.14 with Hermes v0.23.3 and v0.23.6; they do not exercise a live gateway or model.

## Known limits

- Use a private store with trusted participants and OS access controls. Actor labels support attribution. Waypoint provides no authentication, hostile-user isolation, tamper evidence or automatic redaction. See [security and reporting](SECURITY.md).
- Mission mutation windows and reservation leases use the host wall clock. Waypoint keeps evidence when a window expires. Store retention and backups are operator-managed.
- Prototype schema-0 stores require their matching reader. See [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).
