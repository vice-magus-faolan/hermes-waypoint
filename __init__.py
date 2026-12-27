"""Opt-in mission knowledge plugin. No hooks, prompt injection or task lifecycle."""
import json
from pathlib import Path


def _literal_adaptive_binding(value):
    from .board_store import valid_name

    if not isinstance(value, dict) or value.keys() != {"mode", "store", "actor"}:
        return False
    path = value["store"]
    if value["mode"] != "adaptive" or not isinstance(path, str):
        return False
    # Do not resolve or probe a newly saved path, even when deciding whether
    # its shape is comparable. Expanded or legacy bindings are not attested.
    if "${" in path or "\x00" in path or not Path(path).is_absolute():
        return False
    try:
        valid_name(value["actor"])
    except ValueError:
        return False
    return True


def _check_mission(params):
    from .board_store import Refused, valid_name

    if set(params) != {"action", "mission"}:
        raise Refused("invalid mission check request")
    try:
        return valid_name(params["mission"])
    except Refused:
        raise Refused("invalid mission check request") from None


def _check_store(app, mission):
    try:
        store = app.store()
    except (ValueError, OSError, RuntimeError):
        return {"state": "store unavailable"}
    return store.check(mission)


def _is_check(params):
    return isinstance(params, dict) and params.get("action") == "check"


def _run(app, params):
    if _is_check(params):
        return _check_store(app, _check_mission(params))
    return app.handle(params)


def _manual_run(app, captured, saved, params):
    if not _is_check(params):
        return app.handle(params)
    mission = _check_mission(params)
    if not _literal_adaptive_binding(saved):
        return {"state": "binding unverified"}
    if saved != captured:
        return {"state": "binding mismatch"}
    return _check_store(app, mission)


def _legacy_route(guided_state, binding):
    from .board_store import Refused, require
    from .guided import read_settings

    if not isinstance(binding, dict) or set(binding) - {"mode", "store", "actor"}:
        raise ValueError("invalid Waypoint binding: expected mode, store and actor")
    receipt = guided_state.discover() if not binding else None
    if receipt:
        binding = dict(mode="adaptive", store=receipt.store, actor=receipt.actor)
    mode = binding.get("mode", "direct")
    if mode not in {"direct", "managed", "adaptive"}:
        raise ValueError("unknown Waypoint mode")
    if mode != "adaptive":
        return None
    path = binding.get("store")
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError("Waypoint binding.store must be an absolute dedicated store path")
    from .mission import Application

    captured = dict(mode="adaptive", store=path, actor=binding.get("actor"))
    selection = receipt.selection if receipt else None
    anchor = (selection.mission, selection.record) if selection else None
    app = Application(mode="adaptive", store_path=path, actor=captured["actor"], invitation_anchor=anchor)
    if not receipt:
        app.store()  # validate native binding only; no connection/initialization

    def route(params, **_):
        try:
            settings = read_settings(guided_state.config_path, guided_state.plugin_id)
        except Refused:
            settings = {}
        require(settings.get("participation") != "session", "stale Waypoint profile registration")
        if selection is None:
            return _manual_run(app, captured, settings.get("binding", {}), params)
        if guided_state.discover() != receipt:
            state = "guided registration stale or unverified"
            if _is_check(params):
                return {"state": state}
            raise Refused(state)
        require(isinstance(params, dict) and params.get("mission") == selection.mission,
                "guided mission mismatch")
        return _run(app, params)

    return route, selection.mission if selection else None


def register(ctx):
    from .guided import Guided, capture_config_path, register_cli
    from .participation import Sessions

    binding = ctx.get_config("binding", {})
    guided = Guided(capture_config_path(), ctx.plugin_id, binding)
    sessions = Sessions(guided)
    mode = ctx.get_config("participation", "profile")
    register_cli(ctx, guided, sessions, mode)
    if mode == "session":
        def route(params, **context):
            return sessions.dispatch(params, run=_run, **context)

        _register_tool(ctx, route, session_mode=True)
    elif mode == "profile":
        legacy = _legacy_route(guided, binding)
        if legacy is not None:
            route, invited_mission = legacy
            _register_tool(ctx, route, invited_mission=invited_mission)
    else:
        raise ValueError("unknown Waypoint participation mode")


def _register_tool(ctx, route, *, session_mode=False, invited_mission=None):
    from .board_store import MAX_DETAIL_IDS
    from .mission import ACTIONS

    scope_description = (
        "Only this Hermes session's operator-selected mission is available; ask the operator for its exact ID. "
        "A local managed worker can use only check, guide and detail. "
        if session_mode else ""
    )
    schema = {
        "name": "mission_knowledge",
        "description": (
            "Record sanitized mission knowledge and read relevant records before contributing. "
            f"{scope_description}Use check with an exact mission ID to see mission readability and "
            "mutation readiness without returning mission contents. "
            "Evidence is recorded, not verified, and grants no task or workspace authority. "
            'Append example: {"action":"append","mission":"parser-investigation","kind":"evidence",'
            '"text":"The parse failed without cache. Log: https://example.invalid/parser-log"} '
            "Ordinary append needs no reservation. Use exact existing Waypoint record IDs from "
            "the same mission in refs. Put URLs and artifact paths in text. Use native_task only "
            "for intent records and put task pointers in text when appending evidence. "
            "Use page with kind=intent to check held, available or unavailable investigations "
            "and see filed attempt counts and linked evidence before reserving. Omit kind to "
            "browse all records or supply one kind to filter. For known IDs, start with detail "
            "to read full records. Page and detail show bounded direct challenge and supersession links. "
            "Returned intents include readiness on page and in scalar or ordered batch detail. "
            "Use guide for bounded evidence-linked investigation and collaboration openings; "
            "follow its pointers with detail. It does not assign work or verify conclusions. "
            "Its unlisted field names records that no guide item lists or points to, newest first; "
            "read those too before calling a mission empty or a handoff complete. "
            "Use changes without since to get a checkpoint and keep it. Later, pass it as since to "
            "list records appended after it, and repeat with each returned checkpoint until "
            "remaining is 0. A checkpoint is a position, not permission to read a mission."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": [*ACTIONS, "check"]},
                "mission": {"type": "string"},
                "kind": {"type": "string", "description": "Record kind for append or optional filter for page."},
                "text": {"type": "string", "maxLength": 2000,
                         "description": "Sanitized record text, including any URLs, artifact paths or evidence task pointers."},
                "refs": {"type": "array", "items": {"type": "string"}, "maxItems": 16,
                         "description": "Exact existing Waypoint record IDs from the same mission."},
                "polarity": {"type": "string", "enum": ["positive", "negative", "unknown"]},
                "native_task": {"type": "string", "description": "Optional board/t_<id> pointer for an intent."},
                "intent": {"type": "string"},
                "token": {"type": "string"}, "ttl": {"type": "integer", "minimum": 1, "maximum": 300},
                "record_id": {"type": "string", "description": "Exact Waypoint record ID for detail. Use alone."},
                "record_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                               "maxItems": MAX_DETAIL_IDS,
                               "description": "Distinct exact IDs from this mission for detail. Use alone. Results are in request order."},
                "since": {"type": "string",
                          "description": "For changes: a returned checkpoint, any exact record ID from this mission, "
                                         "or start to list from the beginning."},
                "offset": {"type": "integer", "minimum": 0, "maximum": 128},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "required": ["action", "mission"], "additionalProperties": False,
        },
    }

    if invited_mission:
        schema["parameters"]["properties"]["mission"]["enum"] = [invited_mission]

    def handle(params, *, session_id=None, conversation_id=None, turn_origin=None, **_):
        try:
            result = route(params, session_id=session_id, conversation_id=conversation_id, turn_origin=turn_origin)
            return json.dumps({"ok": True, "result": result}, ensure_ascii=False)
        except (ValueError, TypeError) as error:
            return json.dumps({"ok": False, "error": str(error)})

    ctx.register_tool(name="mission_knowledge", toolset="mission_knowledge", schema=schema, handler=handle)
    ctx.register_skill("adaptive-exploration",
                       Path(__file__).parent / "skills" / "adaptive-exploration" / "SKILL.md",
                       description="Choose direct, managed or evidence-led adaptive work.")
