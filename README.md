# Adaptive collaboration: isolated proof of concept

An opt-in mission-knowledge tool derived from Pwn Board. It preserves scoped evidence, assumptions, negative results and challenges across processes. Native Kanban remains the only executable-work, workspace and review authority. No background worker, prompt hook, automatic capture or network dependency.

## Run

Python 3.14 stdlib is the exercised standalone environment. From the source directory:

```sh
python3 -m unittest discover -s tests -v
python3 mission.py direct
python3 mission.py managed
```

Direct mode uses no store or mission schema. Managed mode delegates delivery to existing native specialist workflows; it does not dispatch anything itself. Adaptive mode uses an explicit operator-created domain store. See [operations](OPERATIONS.md) for setup and complete examples, and the source-owned [exploration skill](skills/adaptive-exploration/SKILL.md) for the protocol.

## Boundaries

- `mission.py`: lazy operator CLI and bound application interface.
- `board_store.py`: transactional domain persistence and mission-local relationships.
- `__init__.py` / `plugin.yaml`: opt-in native tool registration adapter.
- One shared `mission-knowledge.sqlite3` path is bound outside model arguments. Actor labels are attribution, not authentication; same-UID peers are trusted.
- An intent's optional `board/t_<id>` reference is a pointer to an existing native task, not proof it exists or a new work grant. Proposed investigations need not be executable tasks. Obtain real native task/workspace ownership before changing artifacts.
- Facts require evidence references; this proves recorded linkage, not correct interpretation. All history is append-only except current mission budget/cancellation and reservation lifecycle fields.

## Evidence and limitations

The canonical tests exercise real SQLite writes, two independently eligible concurrent interpreters with one reservation winner, abandoned-holder expiry/recovery, stale-token rejection, two isolated-home readers, fresh-process reconstruction, negative/challenge history, mission isolation, bounded views, backup/restore, cancellation and state-free direct/managed routes. Actors and comparison evidence are synthetic fixtures, not actual named-profile/model investigation or performance results. Plugin registration is tested with a context-shaped collector, not claimed as installed Hermes compatibility.

No production installation, native Kanban fixture, messaging round-trip, named-model trial, hosted CI or adoption improvement is established by those tests. The repository has no remote. Native plugin admission against the installed unmodified runtime and independent exact-source review remain separate from standalone results; paired evaluation is coordinator-owned. Lease expiry uses host wall time: clock adjustments can delay or accelerate expiry; tokens still fence a replaced holder. This POC does not provide hostile-user isolation, tamper-evident history, schema migration or permanent archival scalability.

See [NOTICE](NOTICE.md) and [LICENSE](LICENSE).
