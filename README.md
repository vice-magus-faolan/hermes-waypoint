# Hermes Waypoint

Waypoint gives Hermes sessions and explicitly participating profiles a shared place to record deliberate evidence during an uncertain investigation. Keep concise findings, failed approaches and challenges so the next session can pick up from specific records.

- Use **direct** work for a simple task with a clear solution.
- Use **managed** work when the implementation is understood and needs native specialist tasks or independent review. Native Kanban owns executable work, workspace ownership and review.
- Use **adaptive** work when uncertainty makes shared investigation evidence worth keeping. Return to direct or managed work once the uncertainty is resolved.

Waypoint 0.1.0-alpha.1 is an opt-in alpha. Use a private store with trusted participants who have authorized access to it. Actor labels identify contributors. Anyone with filesystem write access can modify the store. Record sanitized summaries and treat stored text as untrusted evidence. See [store trust and profile isolation](OPERATIONS.md#store-trust-and-profile-isolation).

## First mission

### 1. Install disabled in one profile

Use Python 3.14 and one of the [pinned Hermes versions](#compatibility-checks). Choose a fresh profile name, or use an existing named profile you are authorized to configure and skip the create command.

The [v0.1.0-alpha.1 prerelease](https://github.com/vice-magus-faolan/hermes-waypoint/releases/tag/v0.1.0-alpha.1) is private. This quickstart pins a newer reviewed preview commit. Your normal Git access to the private repository must already work. Run these blocks in the same dedicated shell so an unexpected error stops the walkthrough.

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

Continue only if Waypoint is absent and its binding is unset or empty. “Config key not set” is expected for an unused binding. If there is already an installation or binding, use [operations](OPERATIONS.md) to decide whether to keep it.

```sh
hermes -p "$profile" plugins install https://github.com/vice-magus-faolan/hermes-waypoint.git \
  --ref 51ad3d10da04fd4a7d5447661b64394b1048e033 --yes-deps --no-enable
hermes -p "$profile" plugins list
config_path=$(hermes -p "$profile" config path)
```

Confirm that Waypoint is listed as disabled before continuing.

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

Replace `REPLACE_WITH_RETURNED_ID` with the exact ID returned by append or page. Start with detail when a peer already gave you an ID. See [participation and record links](OPERATIONS.md#participate-without-creating-another-task-queue) and the [bundled exploration skill](skills/adaptive-exploration/SKILL.md).

### 5. Stop or read later

Stop participating sessions, then disable Waypoint in the selected profile.

```sh
hermes -p "$profile" plugins disable hermes-waypoint
```

Evidence remains available through the standalone CLI. See [read, deactivate and troubleshoot](OPERATIONS.md#read-deactivate-and-troubleshoot), [suspend or resume a mission](OPERATIONS.md#suspend-and-explicitly-resume-the-same-mission) and [backup and recovery](OPERATIONS.md#backup-version-pinned-recovery-and-rollback).

## Compatibility checks

The compatibility suite uses Python 3.14 and unmodified Hermes at two fixed revisions. The floor is v0.23.3; these checks do not imply support for every other release.

| CI job | Hermes tag | Expected commit |
| --- | --- | --- |
| `standalone-tests` | `v0.23.3` | `caafe5389ae585ef77387a962aee05b1bcf17029` |
| `standalone-tests-current` | `v0.23.6` | `a6d60eda2aa6d0bf59189a79647ca8e35600a141` |

The [workflow](.github/workflows/tests.yml) runs on PR heads and main pushes. Both jobs use their pinned upstream `uv.lock` and run native validation, Doctor and the full product suite offline with a read-only committed source snapshot and disposable non-root state. The native suite exercises install, enable, disable and scoped dispatch with local Git fixtures and temporary profile homes.

`standalone-tests-current` then follows the First mission shell blocks in the same container. It installs from a local Git fixture reconstructed from the documented preview archive, checks disabled and enabled tool registration in a fresh named profile, and dispatches the documented append, page and detail requests directly through the native registry. The chat instructions above are for your own Hermes session. CI coverage ends at local installation and tool dispatch, without exercising private Git authentication, a live gateway or model responses.

On a Docker-capable contributor host, prepare a fresh owned directory for the committed snapshot and build both images.

```sh
umask 022
mkdir ../waypoint-test-source &&
  git -c tar.umask=0022 archive HEAD | tar -x -C ../waypoint-test-source

docker build -t hermes-waypoint-tests:0.23.3 - < tests/Dockerfile
docker build -t hermes-waypoint-tests:0.23.6 \
  --build-arg HERMES_TAG=v0.23.6 \
  --build-arg HERMES_COMMIT=a6d60eda2aa6d0bf59189a79647ca8e35600a141 - < tests/Dockerfile
```

Run the verifier for each image. Choose a fresh project label per run and keep personal checkouts, live databases, homes and credentials outside the mount.

```sh
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:0.23.3 WAYPOINT_TEST_PROJECT=waypoint-floor-unique-run \
  bash scripts/verify-docker.sh ../waypoint-test-source
WAYPOINT_TEST_IMAGE=hermes-waypoint-tests:0.23.6 WAYPOINT_TEST_PROJECT=waypoint-current-unique-run \
  bash scripts/verify-docker.sh ../waypoint-test-source
```

If cached uv seed data is stale, rerun the affected image's build command with `--no-cache`, retaining the same tag and commit inputs. Rerun its verifier command with the rebuilt image and a fresh project label.

Maintainer `jabez007`. See [NOTICE](NOTICE.md) and [LICENSE](LICENSE) for MIT/Pwn Board attribution and CAIRN's conceptual influence.
