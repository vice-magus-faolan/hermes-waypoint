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
    from .mission import ACTIONS, Application

    app = Application(mode="adaptive", store_path=binding.get("store"),
                      actor=binding.get("actor"))
    app.store()  # validate binding only; no connection/initialization
    schema = {
        "name": "mission_knowledge",
        "description": "Explicit sanitized mission understanding; not task/workspace authority. Read relevant pages before contributing. Evidence is recorded, not verified.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "mission": {"type": "string"},
                "kind": {"type": "string"}, "text": {"type": "string", "maxLength": 2000},
                "refs": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                "polarity": {"type": "string", "enum": ["positive", "negative", "unknown"]},
                "native_task": {"type": "string"}, "intent": {"type": "string"},
                "token": {"type": "string"}, "ttl": {"type": "integer", "minimum": 1, "maximum": 300},
                "record_id": {"type": "string"},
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
