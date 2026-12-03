# Hermes Waypoint

An opt-in mission-knowledge tool derived from Pwn Board. It preserves scoped evidence, assumptions, negative results and challenges across processes. Native Kanban remains the only executable-work, workspace and review authority. No background worker, prompt hook, automatic capture or network dependency.

Maintainer: `jabez007`. Repository: [vice-magus-faolan/hermes-waypoint](https://github.com/vice-magus-faolan/hermes-waypoint) (private; access required).

## Run

Python 3.14 stdlib is the exercised standalone environment:

```sh
git clone https://github.com/vice-magus-faolan/hermes-waypoint.git
cd hermes-waypoint
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
python3 mission.py direct
python3 mission.py managed
```

Direct mode uses no store or mission schema. Managed mode delegates delivery to existing native specialist workflows; it does not dispatch anything itself. Adaptive mode uses an explicit operator-created domain store. See [operations](OPERATIONS.md) for setup, native installation boundaries and complete examples, and the source-owned [exploration skill](skills/adaptive-exploration/SKILL.md) for the protocol.

## Native integration check

With Hermes already installed and bootstrapped, run from this source directory:

```sh
PYTHONDONTWRITEBYTECODE=1 WAYPOINT_NATIVE_TEST=1 \
  hermes --run-module unittest discover -s tests -v
```

The native regression creates temporary isolated plugin/configuration inputs and a new mission store, then uses the real `PluginManager.discover_and_load()`, `PluginContext.register_tool()`, registry schema selection and registered-tool dispatch. It checks operator-bound attribution, negative evidence, mission isolation, unload/reload reconstruction and no tool/domain state in direct or managed mode. It neither installs into an existing profile nor changes the launcher's home/security/delegation environment. Bootstrap runs before the temporary discovery context is bound; do not launch against an empty `HERMES_HOME` or acquire another runtime just for this check.

Exercised runtime: unmodified Hermes **v0.23.3**, commit `caafe5389ae585ef77387a962aee05b1bcf17029`, Python **3.14.9**. This is a tested version, not a claimed minimum compatibility floor. No plugin/application compatibility correction was needed. The plugin ID is now `hermes-waypoint`; the `mission_knowledge` tool, `ADAPTIVE_*` bindings and domain format are unchanged.

## Boundaries

- `mission.py`: lazy operator CLI and bound application interface.
- `board_store.py`: transactional domain persistence and mission-local relationships.
- `__init__.py` / `plugin.yaml`: opt-in native tool registration adapter.
- One shared `mission-knowledge.sqlite3` path is bound outside model arguments. Actor labels are attribution, not authentication; same-UID peers are trusted.
- An intent's optional `board/t_<id>` reference is a pointer to an existing native task, not proof it exists or a new work grant. Proposed investigations need not be executable tasks. Obtain real native task/workspace ownership before changing artifacts.
- Facts require evidence references; this proves recorded linkage, not correct interpretation. All history is append-only except current mission budget/cancellation and reservation lifecycle fields.

## Evidence and limitations

The canonical standalone tests exercise real SQLite writes, independently eligible concurrent interpreters with one reservation winner, abandoned-holder expiry/recovery, stale-token rejection, two isolated-home readers, fresh-process reconstruction, negative/challenge history, mission isolation, bounded views, backup/restore, cancellation and state-free direct/managed routes. Actors and comparisons are synthetic fixtures, not named-profile/model investigation or performance results.

[Hosted CI](https://github.com/vice-magus-faolan/hermes-waypoint/actions/workflows/tests.yml) runs that stdlib suite on Python 3.14 for pull requests and main pushes. This small repository has one shared component, so all changes run the full suite. Native tests are explicitly skipped unless `WAYPOINT_NATIVE_TEST=1`; hosted stdlib checks do not claim installed-Hermes coverage. The native command above exercises the installed runtime separately without new dependencies or core changes.

Registration and model-facing registry schemas do not establish tool selection by a model, messaging round-trips, named-profile participation, provider compatibility, production activation or adoption improvement. Those demonstrations and the matched evaluation remain open. Lease expiry uses host wall time: clock adjustments can delay or accelerate expiry; tokens still fence a replaced holder. Waypoint does not provide hostile-user isolation, tamper-evident history, schema migration or permanent archival scalability.

See [NOTICE](NOTICE.md) and [LICENSE](LICENSE).
