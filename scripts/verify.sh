#!/usr/bin/env bash
# Network-denied runtime verification inside the disposable container.
set -euo pipefail
cd /source
python -m hermes_cli.main --version
python -m hermes_cli.main plugins validate /source
python -m hermes_cli.main plugins doctor /source --ci
WAYPOINT_NATIVE_TEST=1 python -m unittest discover -s tests -v
if [[ -v WAYPOINT_QUICKSTART_BUNDLE ]]; then
    printf '\n=== README first mission (offline staging install) ===\n'
    python /source/scripts/verify-quickstart.py "${WAYPOINT_QUICKSTART_BUNDLE:?quickstart bundle required}"
fi
