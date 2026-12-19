#!/usr/bin/env bash
# SOURCE must be an owned, selected Git snapshot, not a personal checkout/home.
set -euo pipefail
source_root=$(cd "${1:?selected source directory required}" && pwd)
bundle_mount=()
if (( $# >= 2 )); then
    bundle=${2:?quickstart bundle path required}
    expected_sha=${3:?expected quickstart checkout SHA required}
    if [[ ! $expected_sha =~ ^[0-9a-f]{40}$ ]]; then
        printf 'Expected a full lowercase quickstart checkout SHA.\n' >&2
        exit 1
    fi
    bundle_dir=$(cd "$(dirname -- "$bundle")" && pwd)
    bundle="$bundle_dir/$(basename -- "$bundle")"
    if [[ ! -f "$bundle" || ! -r "$bundle" || ! -s "$bundle" ]]; then
        printf 'Missing or unreadable quickstart bundle: %s\n' "$bundle" >&2
        exit 1
    fi
    bundle_mount=(--mount "type=bind,src=$bundle,dst=/waypoint-quickstart.bundle,readonly"
                  --env WAYPOINT_QUICKSTART_BUNDLE=/waypoint-quickstart.bundle
                  --env "WAYPOINT_QUICKSTART_EXPECTED_SHA=$expected_sha")
fi
commit_env=()
if [[ -v WAYPOINT_EXPECTED_HERMES_COMMIT ]]; then
    if [[ ! $WAYPOINT_EXPECTED_HERMES_COMMIT =~ ^[0-9a-f]{40}$ ]]; then
        printf 'Expected a full lowercase Hermes commit SHA.\n' >&2
        exit 1
    fi
    commit_env=(--env "WAYPOINT_EXPECTED_HERMES_COMMIT=$WAYPOINT_EXPECTED_HERMES_COMMIT")
fi
image=${WAYPOINT_TEST_IMAGE:-hermes-waypoint-tests:0.23.3}
project=${WAYPOINT_TEST_PROJECT:?unique run-owned project label required}
name="${project}-tests"
label="com.docker.compose.project=${project}"
cleanup() {
    result=$?
    trap - EXIT
    failed=0
    if containers=$(docker ps -aq --filter "label=$label"); then
        if [[ -n "$containers" ]]; then
            docker container rm -f $containers || failed=1
        fi
    else
        failed=1
    fi
    for resource in container volume network; do
        case "$resource" in
            container) values=$(docker ps -aq --filter "label=$label") && query=0 || query=$? ;;
            volume) values=$(docker volume ls -q --filter "label=$label") && query=0 || query=$? ;;
            network) values=$(docker network ls -q --filter "label=$label") && query=0 || query=$? ;;
        esac
        printf 'cleanup %s query=%s remaining=%s\n' "$resource" "$query" "${values:-none}"
        if [[ "$query" != 0 || -n "$values" ]]; then failed=1; fi
    done
    printf 'product exit=%s cleanup exit=%s\n' "$result" "$failed"
    if [[ "$result" != 0 ]]; then exit "$result"; fi
    exit "$failed"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Build is a separate online step. This invocation cannot acquire dependencies.
docker run --rm --name "$name" --network none --label "$label" \
    --tmpfs /scratch:rw,mode=1777 \
    --mount "type=bind,src=$source_root,dst=/source,readonly" \
    "${bundle_mount[@]}" "${commit_env[@]}" \
    --workdir /source \
    --env PATH=/opt/runtime/bin:/opt/lint/bin:/usr/local/bin:/usr/bin:/bin \
    --env PYTHONPATH=/opt/hermes --env PYTHONDONTWRITEBYTECODE=1 \
    --env WAYPOINT_NATIVE_TEST=1 --env HOME=/scratch --env HERMES_HOME=/scratch/hermes \
    --env TMPDIR=/scratch --env XDG_CACHE_HOME=/scratch/cache \
    "$image" bash /source/scripts/verify.sh
