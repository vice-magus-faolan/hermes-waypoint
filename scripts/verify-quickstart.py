"""Run the README first mission inside the existing offline verifier."""

import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile


README = Path("/source/README.md")
PUBLIC_URL = "https://github.com/vice-magus-faolan/hermes-waypoint.git"
QUICKSTART_TAG = "v0.1.0-alpha.6"


def first_mission():
    readme = README.read_text(encoding="utf-8")
    return readme.split("\n## First mission\n", 1)[1].split("\n## Compatibility checks\n", 1)[0]


def check_registration(stage, config_path, profile, store, actor, expected_sha):
    from hermes_cli.plugins import PluginManager
    from hermes_constants import get_hermes_home
    from tools.registry import registry

    profile_home = Path(config_path).parent
    assert profile_home == Path.home() / ".hermes" / "profiles" / profile, profile_home
    assert get_hermes_home() == profile_home, profile_home
    home = str(profile_home)
    manager = PluginManager(scope_key=home)
    try:
        manager.discover_and_load()
        entry = registry.get_entry("mission_knowledge", scope=home)
        if stage == "installed":
            installed = profile_home / "plugins" / "hermes-waypoint"
            actual = subprocess.check_output(
                ["git", "-C", str(installed), "rev-parse", "HEAD"], text=True
            ).strip()
            assert actual == expected_sha, (actual, expected_sha)
            plugin = next((p for p in manager.list_plugins() if p["key"] == "hermes-waypoint"), None)
            assert plugin is not None, "installed Waypoint missing from native plugin list"
            assert plugin["enabled"] is False, "install --no-enable left Waypoint enabled"
            assert entry is None, "install --no-enable registered mission_knowledge"
            print(f"Installed Git HEAD {actual} in {home}; Waypoint disabled, mission_knowledge absent.", flush=True)
        elif stage == "disabled":
            assert entry is None, "plugins disable left mission_knowledge registered"
            print("Disabled Waypoint; mission_knowledge absent.", flush=True)
        else:
            assert stage == "enabled", stage
            assert entry is not None, "plugins enable did not register mission_knowledge"
            store_path = Path(store)
            assert stat.S_IMODE(store_path.parent.stat().st_mode) == 0o700, store_path.parent
            assert stat.S_IMODE(store_path.stat().st_mode) == 0o600, store_path
            print("Enabled scoped mission_knowledge with a private store.", flush=True)
            check_records(home, actor, registry)
    finally:
        manager.unload()


def check_records(home, actor, registry):
    requests = re.findall(r"^Call mission_knowledge with (\{.*\})\.", first_mission(), re.M)
    append, page, detail = map(json.loads, requests)
    assert [request["action"] for request in (append, page, detail)] == ["append", "page", "detail"]

    def dispatch(request):
        reply = json.loads(registry.dispatch("mission_knowledge", request, scope=home))
        assert reply["ok"], reply
        return reply["result"]

    record_id = dispatch(append)
    assert re.fullmatch(r"r_[a-f0-9]{32}", record_id), record_id
    print(f"Append returned {record_id}.", flush=True)
    assert detail["record_id"] == "REPLACE_WITH_RETURNED_ID", detail
    detail["record_id"] = record_id
    expected = {key: append[key] for key in ("text", "kind", "polarity")}
    expected.update(id=record_id, author=actor)
    records = dispatch(page)["records"]
    row, = records
    assert {key: row[key] for key in expected} == expected, row
    print(f"Page returned the matching record {record_id}.", flush=True)
    row = dispatch(detail)
    assert {key: row[key] for key in expected} == expected, row
    print(f"Exact detail returned the matching record {record_id}.", flush=True)


def check_refused_tags(root, fixture, install, expected_sha):
    """The literal install block must stop before the installer without a lightweight tag."""
    for case, message in (("missing", "Could not resolve"), ("annotated", "Expected exactly one lightweight")):
        repo = root / f"{case}-tag.git"
        subprocess.run(["git", "clone", "--quiet", "--bare", fixture, repo], check=True)

        def git(*args):
            subprocess.run(["git", "-C", repo, "-c", "user.name=Fixture",
                            "-c", "user.email=fixture@example.invalid", *args], check=True)

        git("tag", "-d", QUICKSTART_TAG)
        # Branches that a floating or ambiguous lookup could fall back to.
        for branch in ("main", QUICKSTART_TAG):
            git("update-ref", f"refs/heads/{branch}", expected_sha)
        if case == "annotated":
            git("tag", "-a", "-m", "Annotated fixture", QUICKSTART_TAG, expected_sha)
        script = "\n".join((
            "profile=refused-tag", "hermes() { printf 'INSTALLER REACHED\\n'; }",
            install.replace(PUBLIC_URL, repo.as_uri(), 1),
        ))
        result = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script],
            cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        assert result.returncode == 1 and message in result.stderr, (case, result)
        assert "INSTALLER REACHED" not in result.stdout, (case, result)
        print(f"Install block refused the {case} tag before calling the installer.", flush=True)


def walkthrough(bundle, expected_sha):
    assert re.fullmatch(r"[0-9a-f]{40}", expected_sha), expected_sha
    profile, preflight, install, setup, enable, disable = re.findall(
        r"^```sh\n(.*?)^```$", first_mission(), re.M | re.S
    )
    assert install.count(PUBLIC_URL) == 1 and f"waypoint_url={PUBLIC_URL}" in install.splitlines(), (
        "Expected the literal public Git URL in the README install assignment"
    )

    with tempfile.TemporaryDirectory(prefix="quickstart-", dir="/scratch") as scratch:
        root = Path(scratch)
        fixture = root / "hermes-waypoint.git"
        subprocess.run(
            ["git", "clone", "--bare", "--branch", QUICKSTART_TAG, bundle, fixture],
            check=True,
        )

        check_refused_tags(root, fixture, install, expected_sha)

        # Hermes isolates Git config. Substitute only the transport for offline CI;
        # the README still resolves the tag and passes its SHA to the native installer.
        install = install.replace(PUBLIC_URL, fixture.as_uri(), 1)
        workdir = root / "first mission's workspace"
        workdir.mkdir()
        script = "\n".join((
            "hermes() { python -m hermes_cli.main \"$@\"; }",
            'check_registration() { HERMES_HOME="${config_path%/*}" python '
            + shlex.quote(str(Path(__file__).resolve()))
            + f' "$1" "$config_path" "$profile" "${{store-}}" "$actor" {expected_sha}; }}',
            profile, preflight, install,
            f'test "$waypoint_sha" = {expected_sha}',
            'printf "Offline quickstart resolved %s from fixture %s\\n" "$waypoint_sha" "$waypoint_url"',
            "check_registration installed", setup,
            enable, "check_registration enabled",
            disable, "check_registration disabled",
        ))
        subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script],
            cwd=workdir,
            env={**os.environ, "HOME": str(root), "HERMES_HOME": str(root / ".hermes"),
                 "TMPDIR": str(root), "XDG_CACHE_HOME": str(root / "cache")},
            stdin=subprocess.DEVNULL,
            check=True,
        )
    print("README first mission completed.", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        walkthrough(Path(sys.argv[1]), sys.argv[2])
    else:
        check_registration(*sys.argv[1:])
