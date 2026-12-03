# Hermes Waypoint — experimental alpha

**0.1.0-alpha.1 · opt-in · install disabled.** Waypoint preserves concise mission evidence, assumptions, negative findings and challenges across sessions and explicitly participating profiles. Native Kanban remains authoritative for executable work, workspace ownership and review. No Desktop, service, background worker, automatic capture, model calls or core fork is required.

Maintainer: `jabez007`. [Private repository](https://github.com/vice-magus-faolan/hermes-waypoint) (access required). This is an experimental capability, not a default workflow or a claim of comparative superiority. The original inconclusive evaluation remains closed; ordinary use does not require another experiment.

## Install and deliberately activate

Use an existing authorized Hermes profile and a **reviewed full 40-hex release commit** from the private prerelease. Installation and activation are separate decisions:

```sh
hermes plugins install https://github.com/vice-magus-faolan/hermes-waypoint.git \
  --ref REVIEWED_FULL_40_HEX_COMMIT --yes-deps --no-enable
hermes plugins list
```

Replace the placeholder with the actual release SHA; it intentionally is not executable as written. No Python dependencies are declared by this plugin. Do not enable globally. Follow [operations](OPERATIONS.md) to initialize a private store, bind each participating profile and explicitly enable the plugin. Unconfigured/direct/managed registration exposes no tool or skill and creates no domain state. With adaptive binding, the bundled skill is available as `hermes-waypoint:adaptive-exploration`.

```sh
hermes plugins disable hermes-waypoint
```

Disable through the same selected profile. Already-running sessions may retain their registered tools until unloaded or replaced through Hermes's ordinary lifecycle; do not assume disable retracts an in-flight call. Stop participating callers when suspending immediately. Evidence is not deleted by disablement.

## Choose the lightest workflow

- **Direct:** a simple, understood task. No mission store is needed.
- **Managed:** understood implementation using native specialist tasks and independent review. Waypoint does not dispatch those tasks.
- **Adaptive:** genuine uncertainty, multiple approaches or useful cross-session investigation. Read relevant bounded state, investigate permitted work and record peer-useful positive or negative evidence. Transition back to managed/direct work when the uncertainty is resolved.

See the [bundled exploration skill](skills/adaptive-exploration/SKILL.md) and [operator guide](OPERATIONS.md) for participation, suspension, fresh continuation grants and recovery.

## Compatibility and verification

The runtime target is **unmodified Hermes v0.23.3**, commit `caafe5389ae585ef77387a962aee05b1bcf17029`, Python 3.14. This is the selected compatibility target, not a promise about other releases. The alpha manifest uses the native prerelease version string `0.1.0-alpha.1`.

[Hosted acceptance](https://github.com/vice-magus-faolan/hermes-waypoint/actions/workflows/tests.yml) builds the official runtime using its committed dependency lock, then runs network-denied validation, Doctor and all product tests in a disposable non-root Docker container. The existing `standalone-tests` job name is retained. One shared component means the full suite runs for PRs and main pushes; no duplicate topic-push suite is added.

Contributor commands on a Docker-capable development host:

```sh
docker build -t hermes-waypoint-tests:0.23.3 - < tests/Dockerfile
# Use a fresh owned directory outside the checkout for committed inputs:
mkdir ../waypoint-test-source
umask 022
git -c tar.umask=0022 archive HEAD | tar -x -C ../waypoint-test-source
WAYPOINT_TEST_PROJECT=waypoint-local-unique-run \
  bash scripts/verify-docker.sh ../waypoint-test-source
```

Use a unique project label for each run. The selected snapshot must be readable by the container's non-root user; keep the containing evidence/log directory private, and make only the deliberately selected source readable. The wrapper preserves the product exit, removes its own containers on success/failure and checks its container/volume/network labels. Do not mount a personal checkout, home, live board DB or credentials. The native suite invokes actual install/enable/disable handlers against local Git fixtures and separate temporary homes, plus genuine scoped discovery, registration and registry dispatch. It does not test private-repository authentication or live gateway propagation. Domain regressions cover concurrent reservation/recovery, explicit shared contributions, mission isolation, pause/expiry/resume, unchanged history on refused grants and foreign-store refusal. Fixtures are synthetic, not new named-model trials.

## Architecture and limits

- `mission.py`: lazy standalone operator CLI and model-facing application. Operator grant actions are not model tool actions.
- `board_store.py`: independent transactional SQLite knowledge, bounded records and retained grant/reservation history.
- `__init__.py` / `plugin.yaml`: profile-scoped native binding and explicit tool/skill registration. Native registration ignores `ADAPTIVE_*`; the standalone CLI retains those explicit environment bindings.
- Actor labels and shared access under one UID are **not ACLs**. Peers must be trusted; model arguments cannot choose the store, actor or spending grants. Normal native permissions still apply to every effect, including running the operator CLI.
- Evidence references establish recorded linkage, not truth. No indiscriminate transcript/output capture, secret-redaction guarantee, hostile-user isolation, tamper-evident history or automatic archival is provided.
- Mutation windows use host wall time; clock adjustments can change expiry timing. Tokens fence replaced holders. Mission allowances are not agent-turn, coordinator, provider-token or monetary budgets.
- Alpha stores are schema 2. Earlier prototype stores are never silently migrated; keep matching source for [version-pinned recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).

See [NOTICE](NOTICE.md) and [LICENSE](LICENSE) for MIT/Pwn Board attribution and CAIRN's conceptual influence.
