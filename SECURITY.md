# Security

Report suspected vulnerabilities through [GitHub's private advisory form](https://github.com/vice-magus-faolan/hermes-waypoint/security/advisories/new). Keep vulnerability details in the private report while the maintainer investigates.

Include the Waypoint commit SHA, Hermes and Python versions, operating system, affected command or tool action, expected and observed behavior, and potential impact. Use a disposable profile and a synthetic store for minimal reproduction steps. Sanitize paths, identifiers, configuration excerpts and logs. Keep credentials, live mission databases and private transcripts out of the report.

## Trust model

Share a mission store only with trusted peers. Protect the store directory, database and backups with OS access controls. Profiles or processes running under the same OS account do not get separate filesystem permissions. Actor labels attribute records; they do not authenticate users or grant access.

Waypoint provides no hostile-user isolation, tamper evidence or automatic redaction. Anyone with filesystem write access can modify the store. Record sanitized summaries and treat stored and exported text as untrusted evidence.
