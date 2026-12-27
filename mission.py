"""Explicit operator CLI and model-facing bound mission application."""
from __future__ import annotations

import argparse
import json
import os
import sys

# Direct mode must not create sibling-module bytecode or import a store.
sys.dont_write_bytecode = True

ACTIONS = ("append", "page", "detail", "status", "export", "reserve", "finish", "guide", "changes")
FIELDS = {
    "append": {"kind", "text", "refs", "polarity", "native_task"},
    "page": {"offset", "limit", "kind"}, "detail": {"record_id", "record_ids"},
    "guide": {"offset", "limit"}, "changes": {"since", "limit"},
    "status": set(), "export": set(), "reserve": {"intent", "ttl"},
    "finish": {"intent", "token", "text", "polarity", "refs"},
}


class Application:
    """Path/profile are bound by the operator, never tool arguments.

    This constructor is lazy: direct/managed routes have no SQLite dependency,
    state, model schema or prompt contribution. No hook is registered in any mode.
    """

    def __init__(self, *, mode="direct", store_path=None, actor=None, invitation_anchor=None):
        if mode not in {"direct", "managed", "adaptive"}:
            raise ValueError("unknown mode")
        self.mode = mode
        self.store_path = store_path
        self.actor = actor
        self.invitation_anchor = invitation_anchor

    def store(self):
        if self.mode != "adaptive" or not self.store_path or not self.actor:
            raise ValueError("explicit adaptive store/profile binding required")
        if __package__:
            from .board_store import Store, valid_name
        else:
            from board_store import Store, valid_name
        valid_name(self.actor)
        store = Store(self.store_path, invitation_anchor=self.invitation_anchor)
        if self.invitation_anchor is not None and str(store.path) != self.store_path:
            raise ValueError("store selection mismatch")
        return store

    def handle(self, params, **kwargs):
        """Deliberate sanitized knowledge only; ignores runtime routing metadata."""
        if self.mode != "adaptive":
            raise ValueError("mission operations are disabled")
        if not isinstance(params, dict):
            raise ValueError("request must be an object")
        action = params.get("action")
        if not isinstance(action, str) or action not in ACTIONS:
            raise ValueError("unsupported action")
        if set(params) - {"action", "mission"} - FIELDS[action]:
            raise ValueError("unknown request fields; path/actor are operator-bound")
        mission = params.get("mission")
        arguments = {key: value for key, value in params.items() if key not in {"action", "mission"}}
        store = self.store()
        if "record_ids" in arguments:
            if "record_id" in arguments:
                raise ValueError("record_id and record_ids are mutually exclusive")
            return store.detail_many(mission, arguments["record_ids"])
        if action == "export":
            return store.export_markdown(mission)
        method = getattr(store, action)
        if action in {"append", "reserve", "finish"}:
            arguments["actor"] = self.actor
        return method(mission, **arguments)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("direct", "managed", "adaptive"))
    parser.add_argument("--action", choices=(*ACTIONS, "initialize", "create", "cancel", "pause", "resume", "backup"))
    parser.add_argument("--mission")
    parser.add_argument("--payload", default="{}", help="explicit sanitized JSON, at most 16 KiB UTF-8")
    args = parser.parse_args(argv)
    if args.mode != "adaptive":
        if args.action or args.mission or args.payload != "{}":
            raise ValueError("direct/managed modes do not accept mission operations")
        print("ordinary execution" if args.mode == "direct" else "native specialist delivery")
        return 0
    if len(args.payload.encode("utf-8")) > 16384:
        raise ValueError("payload exceeds 16 KiB UTF-8")
    payload = json.loads(args.payload)
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    app = Application(mode="adaptive", store_path=os.environ.get("ADAPTIVE_STORE"),
                      actor=os.environ.get("ADAPTIVE_PROFILE"))
    store = app.store()
    if args.action == "initialize":
        if payload or args.mission:
            raise ValueError("initialize takes no payload or mission")
        store.initialize(store.path)
        result = "initialized independent mission knowledge store"
    elif args.action in {"create", "cancel", "pause", "resume"}:
        if "actor" in payload:
            raise ValueError("actor is operator-bound")
        result = getattr(store, args.action)(args.mission, actor=app.actor, **payload)
    elif args.action == "backup":
        if set(payload) != {"destination"} or args.mission:
            raise ValueError("backup requires only an operator destination")
        store.backup(payload["destination"])
        result = "backup complete"
    else:
        result = app.handle({**payload, "action": args.action, "mission": args.mission})
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, TypeError, OSError) as error:
        print(f"mission: {error}", file=sys.stderr)
        raise SystemExit(2)
