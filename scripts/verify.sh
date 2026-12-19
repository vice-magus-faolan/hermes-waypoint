#!/usr/bin/env bash
# Network-denied runtime verification inside the disposable container.
set -euo pipefail
cd /source
# Identify the runtime from the imported checkout itself, not the image name.
hermes_root=$(python -c 'import pathlib, hermes_cli; print(pathlib.Path(hermes_cli.__file__).resolve().parents[1])')
hermes_commit=$(git -C "$hermes_root" rev-parse HEAD)
printf 'Hermes source: %s\nHermes commit: %s\n' "$hermes_root" "$hermes_commit"
python --version
if [[ -n $(git -C "$hermes_root" status --porcelain --untracked-files=no) ]]; then
    printf 'Hermes checkout has modified tracked files.\n' >&2
    exit 1
fi
if [[ -v WAYPOINT_EXPECTED_HERMES_COMMIT && $hermes_commit != "$WAYPOINT_EXPECTED_HERMES_COMMIT" ]]; then
    printf 'Expected Hermes commit %s.\n' "$WAYPOINT_EXPECTED_HERMES_COMMIT" >&2
    exit 1
fi
python -m hermes_cli.main --version
python -m hermes_cli.main plugins validate /source
python -m hermes_cli.main plugins doctor /source --ci
WAYPOINT_NATIVE_TEST=1 python -m unittest discover -s tests -v
if [[ -v WAYPOINT_QUICKSTART_BUNDLE || -v WAYPOINT_QUICKSTART_EXPECTED_SHA ]]; then
    printf '\n=== README first mission (offline simulated release tag) ===\n'
    python /source/scripts/verify-quickstart.py "${WAYPOINT_QUICKSTART_BUNDLE:?quickstart bundle required}" \
        "${WAYPOINT_QUICKSTART_EXPECTED_SHA:?expected quickstart checkout SHA required}"
fi
