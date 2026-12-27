# Hermes Waypoint

Waypoint gives Hermes sessions and explicitly participating profiles a shared place to record deliberate evidence during an uncertain investigation. Keep concise findings, failed approaches and challenges so the next session can pick up from specific records.

- Use **direct** work for a simple task with a clear solution.
- Use **managed** work when the implementation is understood and needs native specialist tasks or independent review. Native Kanban owns executable work, workspace ownership and review.
- Use **adaptive** work when uncertainty makes shared investigation evidence worth keeping. Return to direct or managed work once the uncertainty is resolved.

Waypoint is an opt-in alpha. You can install the public source without a GitHub account or token. Mission evidence lives in a private SQLite store you control. Share that store only with trusted participants who have authorized filesystem access. See [Limits](#limits) before sharing a store.

## First mission

### 1. Install disabled in one profile

Install Git, Python 3.14, and one of the [pinned Hermes versions](#compatibility-checks). Choose a fresh profile name, or use an existing named profile you are authorized to configure and skip the create command.

The install block resolves the published lightweight `v0.1.0-alpha.6` tag to the full commit SHA Hermes requires. It stops if the tag cannot be resolved as a lightweight tag.

Before pasting the first block, type `bash` to start a separate Bash process. Run all five steps in that same child shell so the variables carry over. An error can end the child without closing your everyday shell. If that happens, stop and check what completed before continuing.

```sh
set -e
profile=investigator-a # Replace with your authorized profile name.
actor=investigator-a   # Choose a lowercase actor label for this profile.
hermes profile create "$profile" --no-alias --no-credentials
```

```sh
binding_key=plugins.entries.hermes-waypoint.settings.binding
hermes -p "$profile" plugins list
if binding_value=$(hermes -p "$profile" config get "$binding_key" --json 2>&1); then
  if [ "$binding_value" != '{}' ]; then
    printf 'Waypoint already has a binding. See OPERATIONS.md before continuing.\n' >&2
    exit 1
  fi
else
  status=$?
  printf '%s\n' "$binding_value" >&2
  if [ "$status" -ne 1 ] || [ "$binding_value" != "Config key not set: $binding_key" ]; then
    exit "$status"
  fi
fi
```

Continue only if Waypoint is absent and its binding is unset or empty. “Config key not set” is expected for an unused binding. For an existing install or binding, see [Manually bind, check or leave a mission](OPERATIONS.md#manually-bind-check-or-leave-a-mission).

```sh
waypoint_url=https://github.com/vice-magus-faolan/hermes-waypoint.git
waypoint_tag=refs/tags/v0.1.0-alpha.6
# Preserve trailing newlines so the whole lookup response can be checked.
if ! waypoint_row=$(git ls-remote --exit-code "$waypoint_url" "$waypoint_tag" "${waypoint_tag}^{}" && printf '.'); then
  printf 'Could not resolve the published Waypoint alpha.6 tag.\n' >&2
  exit 1
fi
waypoint_sha=${waypoint_row%%$'\t'*}
if [[ ! $waypoint_sha =~ ^[0-9a-f]{40}$ || $waypoint_row != "$waypoint_sha"$'\t'"$waypoint_tag"$'\n.' ]]; then
  printf 'Expected exactly one lightweight Waypoint alpha.6 tag row.\n' >&2
  exit 1
fi
hermes -p "$profile" plugins install "$waypoint_url" \
  --ref "$waypoint_sha" --yes-deps --no-enable
hermes -p "$profile" plugins list
config_path=$(hermes -p "$profile" config path)
```

Confirm that Waypoint is listed as disabled before continuing.

To try the chat in step 4, configure a model for this profile if it does not already have one (`hermes -p "$profile" model`). Do this before creating the mission so you do not spend its mutation window on setup. Any model credentials are separate from the public Git install.

### 2. Create a private store and mission

Use the config path from step 1 to locate the selected profile's installed CLI. Run from a directory you own and choose a fresh directory name if `private-mission` already exists. The example gives the mission 12 mutations and 30 minutes, starting at creation.

```sh
mission_cli="$(dirname "$config_path")/plugins/hermes-waypoint/mission.py"
store="$PWD/private-mission/mission-knowledge.sqlite3"

test -f "$mission_cli"
mkdir -m 700 "$PWD/private-mission"
ADAPTIVE_STORE="$store" ADAPTIVE_PROFILE=operator \
  python3 "$mission_cli" adaptive --action initialize
ADAPTIVE_STORE="$store" ADAPTIVE_PROFILE=operator \
  python3 "$mission_cli" adaptive --action create --mission parser-investigation \
    --payload '{"origin":"Operator-approved investigation","goal":"Find the parser regression cause","acceptance":"Retain a tested hypothesis with evidence","steps":12,"seconds":1800}'
```

### 3. Bind and enable the selected profile

Keep the binding JSON quoted as one argument so paths with spaces and quotes work.

```sh
binding=$(python3 -c 'import json, sys; print(json.dumps(dict(mode="adaptive", store=sys.argv[1], actor=sys.argv[2]), ensure_ascii=False))' "$store" "$actor")
hermes -p "$profile" config set "$binding_key" "$binding"
hermes -p "$profile" plugins enable hermes-waypoint --no-allow-tool-override
hermes -p "$profile" plugins list
hermes -p "$profile" config get "$binding_key"
```

Check that Waypoint is enabled and the binding has your store path and actor label before continuing.

### 4. Append, page and read one exact record

Open a new Hermes session with the same profile using `hermes -p "$profile"`. Send the lines below to the agent one at a time, starting while the mutation window is open. The sample records a fictional finding. Substitute a sanitized observation for a real investigation.

```text
Call mission_knowledge with {"action":"append","mission":"parser-investigation","kind":"evidence","text":"Example finding: the parser still failed with the cache disabled.","polarity":"negative"}. Show me the returned record ID.
Call mission_knowledge with {"action":"page","mission":"parser-investigation","kind":"evidence","limit":5}. Show me the matching record IDs.
Call mission_knowledge with {"action":"detail","mission":"parser-investigation","record_id":"REPLACE_WITH_RETURNED_ID"}. Show me the full record.
```

Replace `REPLACE_WITH_RETURNED_ID` with the exact ID returned by append or page. Start with detail when a peer already gave you an ID. See [guided participation](OPERATIONS.md#guided-participation-in-a-fresh-local-session) for invitations, or [verify in the serving session](OPERATIONS.md#verify-in-the-serving-session) if the tool is missing. See also [participation and record links](OPERATIONS.md#participate-without-creating-another-task-queue) and the [bundled exploration skill](skills/adaptive-exploration/SKILL.md).

### 5. Stop or read later

Stop participating sessions, then disable Waypoint in the selected profile.

```sh
hermes -p "$profile" plugins disable hermes-waypoint
```

Type `exit` to return to your original shell. Evidence remains available through the standalone CLI. See [Manually bind, check or leave a mission](OPERATIONS.md#manually-bind-check-or-leave-a-mission) to clear or restore the saved binding, [suspend or resume a mission](OPERATIONS.md#suspend-and-explicitly-resume-the-same-mission) and [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).

## Find what to investigate

In a selected mission, call `mission_knowledge` with `{"action":"guide","mission":"parser-investigation"}` to find leads, challenges, negative observations and held work. Pass an item's own `id` to `detail` to read beyond its 160-character preview, even when `pointers` is empty. Pass `pointers` to `detail` for related records, at most four IDs per call. Use `next_offset` to inspect omitted items. Corrections are not verdicts: inspect their scope and evidence. Negative observations concern the method actually tested. Coordinate on held work rather than duplicating it. Guide reads are bounded, remain available when a mission is stopped, and do not reserve or assign work. They do not list every record, so an empty guide does not mean an empty mission. A selected [local managed worker](OPERATIONS.md#recover-leave-or-roll-back) can use only `check`, `guide` and `detail`.

### Catch up later

*Added in alpha.6. Local managed workers with frozen settings cannot use `changes`.*

Before you stop, call `mission_knowledge` with `{"action":"changes","mission":"parser-investigation"}` and keep the returned `checkpoint` with your handoff notes. In a later authorized session, send it back as `since`, for example `{"action":"changes","mission":"parser-investigation","since":"r_..."}`. You get the findings, failed approaches, challenges and supersessions recorded since then, with the IDs of the older claims they refer to. `current_leads` separately shows leads as they stand now. See [catch up since a checkpoint](OPERATIONS.md#catch-up-since-a-checkpoint) for paging and what is not tracked.

## Limits

- Actor labels attribute records; they do not authenticate users or grant or restrict access. Rely on filesystem permissions, and share only with trusted participants. Waypoint does not isolate hostile users or provide tamper-evident history. Anyone with filesystem write access can modify the store.
- Waypoint does not automatically redact secrets. Record only sanitized summaries and treat stored or exported text as untrusted evidence.
- Reservation leases and mission mutation windows use the host's wall clock. Clock changes can make them expire earlier or later than expected.

See [store trust and profile isolation](OPERATIONS.md#store-trust-and-profile-isolation) for safe setup and sharing, and [security reporting](SECURITY.md) for vulnerabilities.

For multiple independent investigations in one profile, see [session participation](OPERATIONS.md#participate-in-parallel-sessions). It is opt-in; profile mode remains the default.

## Compatibility checks

The compatibility suite uses Python 3.14 and unmodified Hermes at five fixed revisions. The floor is v0.23.3. These checks do not imply support for releases between or after the listed pins, including other 1.x releases.

| CI job | Hermes tag | Expected commit |
| --- | --- | --- |
| `standalone-tests` | `v0.23.3` | `caafe5389ae585ef77387a962aee05b1bcf17029` |
| `current-pins (v0.23.6)` | `v0.23.6` | `a6d60eda2aa6d0bf59189a79647ca8e35600a141` |
| `current-pins (v1.0.7)` | `v1.0.7` | `364f6582025d4c9c85690e1030924699f175b02d` |
| `current-pins (v1.0.8)` | `v1.0.8` | `a6a705983d77be85fa50121eb5f7768f4f6c321d` |
| `current-pins (v1.1.1)` | `v1.1.1` | `4f19896848cf7d09d934ec99c12f1c2e6c7de6ec` |

The required `standalone-tests-current` check passes only when every `current-pins` leg succeeds.

The [workflow](.github/workflows/tests.yml) tests GitHub's proposed merge result for a pull request and the pushed commit for a push to `main`. Each pinned job uses its upstream `uv.lock` and runs native validation, Doctor and the full product suite offline with a read-only committed source snapshot and disposable non-root state. Before testing, the container checks that the imported Hermes checkout is at the expected commit and has no modified tracked files. The native suite covers install, enable, disable and scoped dispatch. It uses Hermes' executor with two selected sessions and an unselected session in one registration, and checks frozen managed-worker reads in fresh local processes. These tests do not contact a model or run a live gateway.

Each job bundles a simulated lightweight `v0.1.0-alpha.6` tag pointing to the tested checkout in a separate local repository. In the container, the walkthrough runs the First mission shell blocks with only the Git URL replaced by the local fixture. The verifier checks both the SHA resolved by the shell and the installed Git HEAD against the independently supplied checkout SHA. It also confirms that the install block stops before calling the installer when the tag is missing or annotated, even if a branch has the same name. It then checks tool registration in a fresh profile after install, enable and disable, and dispatches the documented append, page and detail calls through the native registry. Public HTTPS acceptance requires the published tag and a separate run of the unmodified install block. The walkthrough does not exercise a live gateway or model responses.

On a Docker-capable contributor host, prepare a fresh owned directory for the committed snapshot and build the images.

```sh
umask 022
mkdir ../waypoint-test-source &&
  git -c tar.umask=0022 archive HEAD | tar -x -C ../waypoint-test-source

docker build -t hermes-waypoint-tests:0.23.3 - < tests/Dockerfile
docker build -t hermes-waypoint-tests:0.23.6 \
  --build-arg HERMES_TAG=v0.23.6 \
  --build-arg HERMES_COMMIT=a6d60eda2aa6d0bf59189a79647ca8e35600a141 - < tests/Dockerfile
docker build -t hermes-waypoint-tests:1.0.7 \
  --build-arg HERMES_TAG=v1.0.7 \
  --build-arg HERMES_COMMIT=364f6582025d4c9c85690e1030924699f175b02d - < tests/Dockerfile
docker build -t hermes-waypoint-tests:1.0.8 \
  --build-arg HERMES_TAG=v1.0.8 \
  --build-arg HERMES_COMMIT=a6a705983d77be85fa50121eb5f7768f4f6c321d - < tests/Dockerfile
docker build -t hermes-waypoint-tests:1.1.1 \
  --build-arg HERMES_TAG=v1.1.1 \
  --build-arg HERMES_COMMIT=4f19896848cf7d09d934ec99c12f1c2e6c7de6ec - < tests/Dockerfile
```

Run the verifier for each image. Choose a fresh project label per run and keep personal checkouts, live databases, homes and credentials outside the mount. Setting `WAYPOINT_EXPECTED_HERMES_COMMIT` makes the run fail unless the image contains that Hermes commit.

```sh
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:0.23.3 WAYPOINT_TEST_PROJECT=waypoint-floor-unique-run \
  WAYPOINT_EXPECTED_HERMES_COMMIT=caafe5389ae585ef77387a962aee05b1bcf17029 \
  bash scripts/verify-docker.sh ../waypoint-test-source
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:0.23.6 WAYPOINT_TEST_PROJECT=waypoint-current-unique-run \
  WAYPOINT_EXPECTED_HERMES_COMMIT=a6d60eda2aa6d0bf59189a79647ca8e35600a141 \
  bash scripts/verify-docker.sh ../waypoint-test-source
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:1.0.7 WAYPOINT_TEST_PROJECT=waypoint-1-0-7-unique-run \
  WAYPOINT_EXPECTED_HERMES_COMMIT=364f6582025d4c9c85690e1030924699f175b02d \
  bash scripts/verify-docker.sh ../waypoint-test-source
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:1.0.8 WAYPOINT_TEST_PROJECT=waypoint-1-0-8-unique-run \
  WAYPOINT_EXPECTED_HERMES_COMMIT=a6a705983d77be85fa50121eb5f7768f4f6c321d \
  bash scripts/verify-docker.sh ../waypoint-test-source
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:1.1.1 WAYPOINT_TEST_PROJECT=waypoint-1-1-1-unique-run \
  WAYPOINT_EXPECTED_HERMES_COMMIT=4f19896848cf7d09d934ec99c12f1c2e6c7de6ec \
  bash scripts/verify-docker.sh ../waypoint-test-source
```

If `test_native_installer_disabled_enable_disable_and_profile_multiplex` fails in the offline verifier with `Failed to fetch: https://pypi.org/simple/wheel/`, the image may have stale uv seed data. Rebuild the affected image with `--no-cache`, retaining the same tag and commit inputs, then rerun the verifier with the rebuilt image and a fresh project label. Diagnose other dependency errors separately.

Maintainer `jabez007`. See [NOTICE](NOTICE.md) and [LICENSE](LICENSE) for MIT/Pwn Board attribution and CAIRN's conceptual influence.
