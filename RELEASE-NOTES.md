# Waypoint 0.1.0-alpha.2 release notes

## Changes since alpha.1

- **Evidence and corrections.** Errors for malformed `refs` now tell you to use exact record IDs from the same mission and put URLs and paths in `text`. Pages and exact reads surface direct challenges and supersessions, with counts for links omitted from the summary. Batch `detail` returns up to four distinct records from the same mission in request order.
- **Intent readiness.** Pages and exact reads show whether an intent is available, held or unavailable. They include filed attempt counts and links to supporting evidence, with recent negative findings first. Readiness reflects the time of the read. A successful reservation is still required to file an attempt.
- **Hermes compatibility.** The verification targets on Python 3.14 are Hermes v0.23.3 (`caafe5389ae585ef77387a962aee05b1bcf17029`) and v0.23.6 (`a6d60eda2aa6d0bf59189a79647ca8e35600a141`). See [compatibility checks](README.md#compatibility-checks).
- **Public quickstart.** The [first mission](README.md#first-mission) installs from a pinned commit without a GitHub account or token. It walks through installing Waypoint disabled, binding a private store, enabling the plugin, recording and reading evidence, and disabling the plugin.

## Known limits

- Use a private store with trusted participants and OS access controls. Actor labels support attribution. Waypoint provides no authentication, hostile-user isolation, tamper evidence or automatic redaction. See [security and reporting](SECURITY.md).
- Mission mutation windows and reservation leases use the host wall clock. Waypoint keeps evidence when a window expires. Store retention and backups are operator-managed.
- Prototype schema-0 stores require their matching reader. See [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).
- Offline compatibility checks cover the two pinned Hermes revisions. They exercise native tool dispatch without a live gateway or model response.
