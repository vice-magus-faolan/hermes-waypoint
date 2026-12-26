"""Operator-selected participation for exact, persisted Hermes session IDs."""
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict, dataclass
import json
import os
import re
import secrets
import sqlite3

from .board_store import REF_RE, Refused, require, valid_name
from .guided import (
    Selection, absolute_path, fingerprint, publish_receipt, read_private_json,
    read_settings, receipt_lock, selected_store,
)


UNSELECTED = "no Waypoint selection for this session"
UNVERIFIED = "session selection unverified"
IDENTITY = "missing, conflicting or stale Hermes session identity"


class NativeSessionUnavailable(Refused):
    """Hermes could not answer the session lookup, rather than denying the identity."""


def _open_native_reader(home):
    # Keep the native storage dependency lazy for standalone and legacy profile use.
    from persistence_assembly import open_persistence_reader
    return open_persistence_reader(home, patience_s=1)


def exact_session(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}", value), IDENTITY)
    return value


def store_identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


@dataclass(frozen=True)
class SessionReceipt:
    session: str
    started: float
    generation: str
    mission: str
    store: str
    actor: str
    device: int
    inode: int
    record: str | None

    def validate(self):
        path = absolute_path(self.store)
        require(path.name == "mission-knowledge.sqlite3" and str(path) == self.store, UNVERIFIED)
        valid_name(self.mission)
        valid_name(self.actor)
        require(type(self.started) in (int, float) and self.started > 0, UNVERIFIED)
        require(type(self.device) is int and type(self.inode) is int, UNVERIFIED)
        require(re.fullmatch(r"[0-9a-f]{32}", self.generation), UNVERIFIED)
        require(self.record is None or REF_RE.fullmatch(self.record), UNVERIFIED)

    def application(self):
        from .mission import Application

        anchor = (self.mission, self.record) if self.record is not None else None
        path = absolute_path(self.store)
        require(path.resolve() == path and store_identity(path) == (self.device, self.inode),
                "selected store changed; verify the original store")
        return Application(mode="adaptive", store_path=self.store, actor=self.actor, invitation_anchor=anchor)


class Sessions:
    def __init__(self, guided):
        self.guided = guided
        self.config_path = guided.config_path

    def settings(self, *, worker_read=False):
        require(os.name == "posix", "session participation requires a local POSIX profile")
        settings = read_settings(self.config_path, self.guided.plugin_id, local=True, worker_read=worker_read)
        require(settings.get("participation") == "session", "session participation is not enabled")
        return settings

    def path(self, session):
        return self.config_path.with_name(f"waypoint-session-{fingerprint(session)}.json")

    def checksum(self, value):
        # Integrity check for damaged/edited or misplaced local files, not authentication.
        return fingerprint(json.dumps([str(self.config_path), value], sort_keys=True, ensure_ascii=True))

    def read(self, path, session):
        try:
            payload = read_private_json(path)
            if payload is None:
                return None
            checksum = payload.pop("checksum", None)
            require(payload.get("session") == session and checksum == self.checksum(payload), UNVERIFIED)
            if payload.keys() != {"session"}:
                receipt = SessionReceipt(**payload)
                receipt.validate()
                return receipt
        except (ValueError, OSError, TypeError, RecursionError):
            raise Refused(UNVERIFIED) from None
        raise Refused("session selection retired; use a fresh Hermes session")

    def publish(self, path, payload):
        publish_receipt(path, {**payload, "checksum": self.checksum(payload)}, durable_rename=True)

    def native_session(self, session, *, conversation=None):
        """Resolve the exact profile row, never a prefix, title or parent fallback."""
        try:
            with _open_native_reader(self.config_path.parent) as reader:
                row = reader.sessions.get(session)
                if row is None or row.archived:
                    raise Refused(IDENTITY)
                if conversation is None:  # operator preview can refer to a natively resumable row
                    require(reader.lineage.resolve_resume_target(session) == session, IDENTITY)
                else:
                    require(row.ended_at is None, IDENTITY)
                    lineage = reader.lineage.lineage(session)
                    root = lineage[0] if lineage else session
                    if root == session:
                        root = reader.lineage.tool_rotation_root(session)
                    require(conversation == root, IDENTITY)
                return row.started_at
        except Refused:
            raise
        except Exception:
            # Native storage can raise raw I/O/SQLite errors or wrap them in
            # persistence errors. None establishes that this identity is stale.
            raise NativeSessionUnavailable("Hermes session storage unavailable") from None

    @contextmanager
    def current(self, session, *, worker_read=False):
        self.settings(worker_read=worker_read)
        path = self.path(session)
        with ExitStack() as stack:
            try:
                stack.enter_context(receipt_lock(path, exclusive=False))
            except FileNotFoundError:
                raise Refused(UNSELECTED) from None
            receipt = self.read(path, session)
            if receipt is None:
                raise Refused(UNSELECTED)
            yield receipt

    def require_native(self, receipt, *, conversation=None):
        require(self.native_session(receipt.session, conversation=conversation) == receipt.started, IDENTITY)

    def dispatch(self, params, *, session_id, conversation_id, turn_origin, run):
        from hermes_scope import TurnScope, current_scope

        session = exact_session(session_id)
        conversation = exact_session(conversation_id)
        require(not turn_origin, IDENTITY)
        scope = current_scope()
        require(not isinstance(scope, TurnScope) or scope.session == session, IDENTITY)
        # Frozen config can attest these reads, not operator commands or mutations.
        worker_read = isinstance(params, dict) and params.get("action") in ("check", "detail", "guide")
        # The shared per-session lock spans the operation, not just receipt lookup.
        # A successful leave waits for admitted work; no later call can rebind this ID.
        try:
            with self.current(session, worker_read=worker_read) as receipt:
                self.require_native(receipt, conversation=conversation)
                require(isinstance(params, dict) and params.get("mission") == receipt.mission,
                        "session mission mismatch")
                return run(receipt.application(), params)
        except (OSError, sqlite3.Error, RuntimeError):
            raise Refused("session selection or store unavailable") from None

    def target(self, args, settings):
        if args.operation == "select":
            return selected_store(args.store), valid_name(args.actor), valid_name(args.mission), None
        if args.operation == "join":
            selection = Selection.parse(args.token)
            return selected_store(args.store), valid_name(args.actor), selection.mission, selection
        if args.guided:
            legacy = self.guided.read()
            if legacy is None:
                raise Refused("no legacy guided selection saved")
            selection = legacy.selection
            return selected_store(legacy.store), legacy.actor, selection.mission, selection
        from . import _literal_adaptive_binding
        binding = settings.get("binding", {})
        require(_literal_adaptive_binding(binding) and binding == self.guided.effective_binding,
                "verified literal adaptive binding required")
        return selected_store(binding["store"]), binding["actor"], valid_name(args.mission), None

    def select(self, args, session):
        self.settings()
        path = self.path(session)
        lock = receipt_lock(path, create=True) if args.confirm else nullcontext()
        with lock:
            started = self.native_session(session)
            current = self.read(path, session)
            store, actor, mission, selection = self.target(args, self.settings())
            device, inode = store_identity(store.path)
            candidate = SessionReceipt(session, started, current.generation if current else secrets.token_hex(16),
                                       mission, str(store.path), actor, device, inode,
                                       selection.record if selection else None)
            require(current is None or current == candidate, "different selection saved for this session")
            if selection:
                selection.validate(store)
            else:
                require(store.check(mission)["state"] == "readable", "selected mission not readable")
            if not args.confirm:
                anchor = f", record {selection.record}" if selection else ""
                print(f"Preview session {session}, mission {mission}{anchor}. Repeat with --confirm to save.")
                return
            if current is None:
                self.publish(path, asdict(candidate))
        print(f"Selection saved for {session}. Run waypoint session continue {session}.")

    def leave(self, session, generation):
        path = self.path(session)
        with receipt_lock(path):
            current = self.read(path, session)
            require(current is not None and generation == current.generation, "session selection does not match")
            self.publish(path, {"session": session})
        print("Session selection retired. Mission data and native settings were not changed.")

    def continue_session(self, receipt):
        print(f"Session {receipt.session}; leave reference: {receipt.generation}")
        try:
            self.require_native(receipt)
        except NativeSessionUnavailable as error:
            print(f"{error}. Check native session storage for this profile and retry.")
            return
        except Refused:
            print("Hermes session is stale. Select the intended store in the current session, or leave this selection.")
            return
        try:
            state = receipt.application().store().check(receipt.mission)
        except (OSError, ValueError, RuntimeError):
            print("Selected store unavailable or changed. Verify the original store; do not initialize a replacement.")
            return
        print("Resume this exact Hermes session, not a new chat or another session from the same profile.")
        print("Mission check: " + json.dumps(state))
        print("mission_knowledge " + json.dumps(dict(action="check", mission=receipt.mission)))
        if receipt.record:
            print("mission_knowledge " + json.dumps(dict(action="detail", mission=receipt.mission,
                                                         record_id=receipt.record)))

    def invite(self, receipt, record):
        self.require_native(receipt)
        store = receipt.application().store()
        token = f"wp1.{receipt.mission}.{record}.{fingerprint(store.path)}"
        selection = Selection.parse(token)
        selection.validate(store, owner=receipt.actor)
        print(selection.token())

    def operator(self, args):
        session = exact_session(args.session)
        if args.operation in {"select", "join", "adopt"}:
            return self.select(args, session)
        if args.operation == "leave":
            self.settings()
            return self.leave(session, args.generation)
        with self.current(session) as receipt:
            if args.operation == "continue":
                self.continue_session(receipt)
            else:
                self.invite(receipt, args.record)

    @staticmethod
    def setup(parser):
        commands = parser.add_subparsers(dest="operation", required=True)
        for action in ("select", "join", "adopt", "continue", "invite", "leave"):
            command = commands.add_parser(action)
            command.add_argument("session", metavar="SESSION_ID")
            if action in {"select", "join", "adopt"}:
                command.add_argument("--confirm", action="store_true")
        select = commands.choices["select"]
        select.add_argument("mission")
        join = commands.choices["join"]
        join.add_argument("token")
        for command in (select, join):
            command.add_argument("--store", required=True)
            command.add_argument("--actor", required=True)
        adopt = commands.choices["adopt"].add_mutually_exclusive_group(required=True)
        adopt.add_argument("--mission")
        adopt.add_argument("--guided", action="store_true")
        commands.choices["invite"].add_argument("record")
        commands.choices["leave"].add_argument("generation")
