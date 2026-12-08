"""Opt-in mission knowledge plugin. No hooks, prompt injection or task lifecycle."""
import json
from pathlib import Path


def _saved_binding(config_path, plugin_id):
    """Read only the selected local profile's literal saved binding for diagnosis."""
    try:
        from hermes_cli.config_backend import ConfigBackendUnavailable

        try:
            from agent.safe_worker_policy import worker_config_snapshot
            from hermes_cli.config import get_config_path, read_user_config_raw
            from hermes_cli.config_backend import supports_file_tooling
            from hermes_scope import current_scope

            scope = current_scope()
            if scope is not None and (not scope.is_local or get_config_path() != config_path):
                return None
            if worker_config_snapshot() is not None or not supports_file_tooling():
                return None  # No bypass of frozen or non-local config.
            # Merged config reads can fall back to old values and write backups.
            # The native raw diagnostic reader does neither and needs no scope switch.
            value = read_user_config_raw(config_path)
        except ConfigBackendUnavailable:
            return None  # Hermes uses a SystemExit subclass; other exits propagate.
    except Exception:
        return None  # Missing helpers or unreadable config must not expose details.
    for key in ("plugins", "entries", plugin_id, "settings", "binding"):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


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


def register(ctx):
    # One profile-scoped snapshot, never ambient process environment or model
    # arguments. Direct/managed register nothing and do not touch domain state.
    binding = ctx.get_config("binding", {})
    if not isinstance(binding, dict) or set(binding) - {"mode", "store", "actor"}:
        raise ValueError("invalid Waypoint binding: expected mode, store and actor")
    mode = binding.get("mode", "direct")
    if mode not in {"direct", "managed", "adaptive"}:
        raise ValueError("unknown Waypoint mode")
    if mode != "adaptive":
        return
    path = binding.get("store")
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError("Waypoint binding.store must be an absolute dedicated store path")
    from hermes_cli.config import get_config_path

    from .board_store import MAX_DETAIL_IDS, Refused, valid_name
    from .mission import ACTIONS, Application

    config_path, plugin_id = get_config_path(), ctx.plugin_id
    captured = dict(mode="adaptive", store=path, actor=binding.get("actor"))
    app = Application(mode="adaptive", store_path=path, actor=captured["actor"])
    app.store()  # validate binding only; no connection/initialization

    def check(params):
        if set(params) != {"action", "mission"}:
            raise Refused("invalid mission check request")
        try:
            mission = valid_name(params["mission"])
        except Refused:
            raise Refused("invalid mission check request") from None

        saved = _saved_binding(config_path, plugin_id)
        if not _literal_adaptive_binding(saved):
            return {"state": "binding unverified"}
        if saved != captured:
            return {"state": "binding mismatch"}
        try:
            store = app.store()
        except (ValueError, OSError, RuntimeError):
            return {"state": "store unavailable"}
        return store.check(mission)

    schema = {
        "name": "mission_knowledge",
        "description": (
            "Record sanitized mission knowledge and read relevant records before contributing. "
            "Use check with an exact mission ID to compare this registration with the saved binding "
            "and see mission readability and mutation readiness without returning mission contents. "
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
            "Returned intents include readiness on page and in scalar or ordered batch detail."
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
                "offset": {"type": "integer", "minimum": 0, "maximum": 128},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "required": ["action", "mission"], "additionalProperties": False,
        },
    }

    def handle(params, **kwargs):
        try:
            result = (check(params) if isinstance(params, dict) and params.get("action") == "check"
                      else app.handle(params))
            return json.dumps({"ok": True, "result": result}, ensure_ascii=False)
        except (ValueError, TypeError) as error:
            return json.dumps({"ok": False, "error": str(error)})

    ctx.register_tool(name="mission_knowledge", toolset="mission_knowledge", schema=schema, handler=handle)
    ctx.register_skill("adaptive-exploration",
                       Path(__file__).parent / "skills" / "adaptive-exploration" / "SKILL.md",
                       description="Choose direct, managed or evidence-led adaptive work.")
