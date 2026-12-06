# Waypoint 0.1.0-alpha.2 release notes

## Changes since alpha.1

- **Evidence and corrections.** Ordinary evidence append needs no reservation. Use exact same-mission record IDs for references. Pages and exact reads surface direct challenges and supersessions, with counts for links omitted from the summary. Exact detail can return up to four records in the order requested.
- **Intent readiness.** Pages and exact reads show whether an intent is available, held or unavailable. They include filed attempt counts and links to supporting evidence, with recent negative findings first. Readiness reflects the time of the read. A successful reservation is still required to file an attempt.
- **SQLite recovery.** Reads can recover an interrupted write by rolling back a hot journal. Open the store with filesystem permissions that allow SQLite to perform recovery. Waypoint still requires an existing database with the expected application identity and schema.
- **Hermes compatibility.** The verification targets on Python 3.14 are Hermes v0.23.3 (`caafe5389ae585ef77387a962aee05b1bcf17029`) and v0.23.6 (`a6d60eda2aa6d0bf59189a79647ca8e35600a141`). See [compatibility checks](README.md#compatibility-checks).
- **Public quickstart.** The [first mission](README.md#first-mission) uses a full staging commit SHA and requires no GitHub account or token for source access. It walks through installation in a disabled state, binding a private store, enabling, recording and reading evidence, and disabling the plugin.

## Install the tagged release after publication

Use the README's staging install while the tag is unavailable. After publication, query the exact tag and its peeled object from the public repository:

```sh
git ls-remote --exit-code https://github.com/vice-magus-faolan/hermes-waypoint.git \
  'refs/tags/v0.1.0-alpha.2' 'refs/tags/v0.1.0-alpha.2^{}'
```

For an annotated tag, use the full commit SHA from the `refs/tags/v0.1.0-alpha.2^{}` line. The direct line for an annotated tag gives the tag object's SHA. For a lightweight tag, use the commit SHA on the sole `refs/tags/v0.1.0-alpha.2` line. If the lookup fails or returns no match, use the README staging path.

In step 1 of the quickstart, substitute that full 40-character commit SHA for the staging SHA in the Hermes install command. Always pass a full commit SHA to `--ref`. Keep `--no-enable` and follow the same preflight and profile binding steps.

## Known limits

- Use a private store with trusted participants and OS access controls. Actor labels support attribution. Waypoint provides no authentication, hostile-user isolation, tamper evidence or automatic redaction. See [security and reporting](SECURITY.md).
- Mission mutation windows and reservation leases use the host wall clock. Waypoint keeps evidence when a window expires. Store retention and backups are operator-managed.
- Prototype schema-0 stores require their matching reader. See [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).
- Offline compatibility checks cover the two pinned Hermes revisions. They exercise native tool dispatch without a live gateway or model response.
