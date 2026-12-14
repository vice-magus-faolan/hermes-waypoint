"""Local operator selection and private profile receipts."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import tempfile

from .board_store import REF_RE, Refused, Store, require, valid_name

RECEIPT_NAME = "waypoint-participation.json"
MAX_RECEIPT = 32768
UNVERIFIED = "local config unverified"


def capture_config_path():
    try:
        from hermes_cli.config_backend import ConfigBackendUnavailable
    except ImportError:
        return None

    try:
        from hermes_cli.config import get_config_path

        return Path(get_config_path())
    except (ConfigBackendUnavailable, Exception):
        return None


def _require_ordinary_worker(config_path, scope):
    # The public snapshot reader does not expose ignore_user_config, and
    # safe_worker_enabled() is false for ignore-only workers. Use the native
    # PID-checked policy (never the raw global); missing policy data denies access.
    from agent.safe_worker_policy import _current_policy
    from hermes_cli.config_backend import FileBackend, get_config_backend
    from hermes_constants import get_routing_process_hermes_home
    from hermes_scope import TurnScope

    policy = _current_policy()
    require(policy is not None and policy.safe_mode is False and policy.ignore_user_config is False, UNVERIFIED)
    home = config_path.parent
    require(isinstance(scope, TurnScope) and scope.home() == str(home), UNVERIFIED)
    require(home.is_absolute() and home == get_routing_process_hermes_home(), UNVERIFIED)
    require(type(get_config_backend()) is FileBackend, UNVERIFIED)


def read_settings(config_path, plugin_id, *, local=False, worker_read=False):
    require(config_path is not None, UNVERIFIED)
    try:
        from hermes_cli.config_backend import ConfigBackendUnavailable
    except ImportError:
        raise Refused(UNVERIFIED) from None

    try:
        from agent.safe_worker_policy import worker_config_snapshot
        from hermes_cli.config import get_config_path, read_user_config_raw
        from hermes_cli.config_backend import supports_file_tooling
        from hermes_constants import get_hermes_home
        from hermes_scope import current_scope

        scope = current_scope()
        require(scope is None or scope.is_local, UNVERIFIED)
        if local or scope is not None:
            require(Path(get_config_path()) == config_path, UNVERIFIED)
        if local:
            require(config_path == Path(get_hermes_home()) / "config.yaml", UNVERIFIED)
        snapshot = worker_config_snapshot()
        if snapshot is not None:
            require(local and worker_read, UNVERIFIED)
            _require_ordinary_worker(config_path, scope)
            value = snapshot
        else:
            require(supports_file_tooling(), UNVERIFIED)
            if local:
                require(config_path.is_file(), UNVERIFIED)
            value = read_user_config_raw(config_path)
    except (ConfigBackendUnavailable, Exception):
        raise Refused(UNVERIFIED) from None
    return _plugin_settings(value, plugin_id)


def _plugin_settings(value, plugin_id):
    for key in ("plugins", "entries", plugin_id, "settings"):
        require(isinstance(value, dict), UNVERIFIED)
        if key not in value:
            return {}
        value = value[key]
    require(isinstance(value, dict), UNVERIFIED)
    return value


def read_binding(config_path, plugin_id, *, local=False):
    return read_settings(config_path, plugin_id, local=local).get("binding", {})


def absolute_path(value):
    require(isinstance(value, str) and "\x00" not in value, "invalid store selection")
    path = Path(value)
    require(path.is_absolute(), "invalid store selection")
    return path


def selected_store(value):
    try:
        return Store(absolute_path(value))
    except (OSError, ValueError, RuntimeError):
        raise Refused("invalid store selection") from None


def fingerprint(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()


@dataclass(frozen=True)
class Selection:
    mission: str
    record: str
    digest: str

    @classmethod
    def parse(cls, token):
        require(isinstance(token, str) and len(token) <= 170, "invalid invitation")
        parts = token.split(".")
        require(len(parts) == 4 and parts[0] == "wp1", "invalid invitation")
        _, mission, record, digest = parts
        require(REF_RE.fullmatch(record) and re.fullmatch(r"[0-9a-f]{64}", digest), "invalid invitation")
        return cls(valid_name(mission), record, digest)

    def token(self):
        return f"wp1.{self.mission}.{self.record}.{self.digest}"

    def validate(self, store, *, owner=None):
        require(self.digest == fingerprint(store.path), "store selection mismatch")
        try:
            with store._db(recover=False) as db:
                mission = db.execute("SELECT owner FROM missions WHERE id=?", (self.mission,)).fetchone()
                record = db.execute("SELECT 1 FROM records WHERE mission=? AND id=?",
                                    (self.mission, self.record)).fetchone()
        except (sqlite3.Error, Refused, OSError, ValueError):
            raise Refused("store unavailable") from None
        require(mission is not None and record is not None, "invitation target missing or stale")
        require(owner is None or mission["owner"] == owner, "mission owner required")


@dataclass(frozen=True)
class Receipt:
    token: str
    store: str
    actor: str
    generation: str

    @property
    def selection(self):
        return Selection.parse(self.token)

    def validate(self):
        path = absolute_path(self.store)
        require(path.name == "mission-knowledge.sqlite3" and str(path) == self.store, "invalid receipt")
        require(self.selection.digest == fingerprint(path), "invalid receipt")
        valid_name(self.actor)
        require(re.fullmatch(r"[0-9a-f]{32}", self.generation), "invalid receipt")

    def matches(self, token, store, actor):
        return (self.token, self.store, self.actor) == (token, store, actor)


def open_private(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                "invalid private file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_private_json(path):
    try:
        fd = open_private(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        payload = stream.read(MAX_RECEIPT + 1)
    require(len(payload) <= MAX_RECEIPT, "invalid receipt")
    value = json.loads(payload)
    require(isinstance(value, dict), "invalid receipt")
    return value


@contextmanager
def receipt_lock(path, *, exclusive=True, create=False):
    import fcntl
    fd = open_private(path.with_suffix(".lock"), os.O_RDWR | (os.O_CREAT if create else 0))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def publish_receipt(path, value, *, durable_rename=False):
    payload = json.dumps(value).encode()
    require(len(payload) <= MAX_RECEIPT, "invalid receipt")
    stream = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".waypoint-", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        if durable_rename:
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


class Guided:
    def __init__(self, config_path, plugin_id, effective_binding):
        self.config_path = config_path
        self.plugin_id = plugin_id
        self.effective_binding = effective_binding
        self.path = config_path.with_name(RECEIPT_NAME) if config_path is not None else None

    def binding(self):
        require(os.name == "posix", "guided participation requires a local POSIX profile")
        return read_binding(self.config_path, self.plugin_id, local=True)

    def unbound(self):
        require(self.binding() == {} and self.effective_binding == {}, "native binding already saved")

    def read(self):
        value = read_private_json(self.path)
        if value is None:
            return None
        receipt = Receipt(**value)
        receipt.validate()
        return receipt

    def discover(self):
        try:
            self.unbound()
            return self.read()
        except (ValueError, OSError, TypeError, RuntimeError):
            return None

    def lock(self):
        return receipt_lock(self.path, create=True)

    def invite(self, args):
        from . import _literal_adaptive_binding

        binding = self.binding()
        require(_literal_adaptive_binding(binding) and binding == self.effective_binding,
                "verified literal adaptive binding required")
        store = selected_store(binding["store"])
        selection = Selection.parse(f"wp1.{args.mission}.{args.record}.{fingerprint(store.path)}")
        selection.validate(store, owner=binding["actor"])
        print(selection.token())

    def join(self, args):
        self.unbound()
        selection = Selection.parse(args.token)
        store = selected_store(args.store)
        actor = valid_name(args.actor)
        require(selection.digest == fingerprint(store.path), "store selection mismatch")
        if args.confirm:
            with self.lock():
                self.unbound()
                self.join_selection(selection, store, actor, confirm=True)
        else:
            self.join_selection(selection, store, actor, confirm=False)

    def join_selection(self, selection, store, actor, *, confirm):
        current = self.read()
        token, path = selection.token(), str(store.path)
        require(current is None or current.matches(token, path, actor), "different guided selection saved")
        selection.validate(store)
        if confirm and current is None:
            publish_receipt(self.path, asdict(Receipt(token, path, actor, secrets.token_hex(16))))
        if confirm:
            print("Guided selection saved. Run waypoint continue in this profile.")
        else:
            print(f"Preview mission {selection.mission}, record {selection.record}. "
                  "Repeat this join with --confirm to save the selection.")

    def continue_session(self, args):
        self.unbound()
        receipt = self.read()
        require(receipt is not None, "no guided selection saved")
        selection = receipt.selection
        selection.validate(selected_store(receipt.store))
        print("Start a fresh local session in this same profile (hermes -p PROFILE, or hermes for default).")
        for action, extra in (("check", {}), ("detail", {"record_id": selection.record})):
            print("mission_knowledge " + json.dumps(dict(action=action, mission=selection.mission, **extra)))

    def leave(self, args):
        self.binding()
        token = Selection.parse(args.token).token()
        with self.lock():
            current = self.read()
            require(current is not None and current.token == token, "guided selection does not match")
            self.path.unlink()
        print("Guided selection cleared.")


def register_cli(ctx, guided, sessions, mode):
    def setup(parser):
        commands = parser.add_subparsers(dest="waypoint_action", required=True)
        invite = commands.add_parser("invite")
        invite.add_argument("mission")
        invite.add_argument("record")
        join = commands.add_parser("join")
        join.add_argument("token")
        join.add_argument("--store", required=True)
        join.add_argument("--actor", required=True)
        join.add_argument("--confirm", action="store_true")
        commands.add_parser("continue")
        commands.add_parser("leave").add_argument("token")
        sessions.setup(commands.add_parser("session"))

    def handle(args):
        actions = {"invite": guided.invite, "join": guided.join,
                   "continue": guided.continue_session, "leave": guided.leave}
        try:
            if args.waypoint_action == "session":
                return sessions.operator(args)
            if mode == "session":
                raise Refused("use waypoint session commands in session participation mode")
            actions[args.waypoint_action](args)
        except Refused as error:
            raise SystemExit(str(error)) from None
        except (OSError, ValueError, TypeError, RuntimeError):
            message = "session selection unavailable" if args.waypoint_action == "session" else "guided selection unavailable"
            raise SystemExit(message) from None

    ctx.register_cli_command(name="waypoint", help="Manage local Waypoint participation",
                             setup_fn=setup, handler_fn=handle,
                             description="Invite, join, continue or leave local Waypoint participation.")
