"""Opt-in mission knowledge plugin. No hooks, prompt injection or task lifecycle."""
import json
import os


def register(ctx):
    # Bind once per registration. Never derive profile/path from model params or
    # redirect Hermes home. Direct/managed register no schema and touch no state.
    if os.environ.get("ADAPTIVE_MODE", "direct") != "adaptive":
        return
    from .mission import ACTIONS, Application

    app = Application(mode="adaptive", store_path=os.environ.get("ADAPTIVE_STORE"),
                      actor=os.environ.get("ADAPTIVE_PROFILE"))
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
