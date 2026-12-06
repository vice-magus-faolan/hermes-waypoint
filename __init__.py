"""Opt-in mission knowledge plugin. No hooks, prompt injection or task lifecycle."""
import json
from pathlib import Path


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
    from .board_store import MAX_DETAIL_IDS
    from .mission import ACTIONS, Application

    app = Application(mode="adaptive", store_path=binding.get("store"),
                      actor=binding.get("actor"))
    app.store()  # validate binding only; no connection/initialization
    schema = {
        "name": "mission_knowledge",
        "description": (
            "Record sanitized mission knowledge and read relevant records before contributing. "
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
                "action": {"type": "string", "enum": list(ACTIONS)},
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
            result = app.handle(params)
            return json.dumps({"ok": True, "result": result}, ensure_ascii=False)
        except (ValueError, TypeError) as error:
            return json.dumps({"ok": False, "error": str(error)})

    ctx.register_tool(name="mission_knowledge", toolset="mission_knowledge", schema=schema, handler=handle)
    ctx.register_skill("adaptive-exploration",
                       Path(__file__).parent / "skills" / "adaptive-exploration" / "SKILL.md",
                       description="Choose direct, managed or evidence-led adaptive work.")
