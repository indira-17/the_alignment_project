"""Parse and validate structured baseline agent responses."""

from __future__ import annotations

import json
import re
from typing import Any


_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from model text. Raises ValueError on failure."""
    if text is None:
        raise ValueError("empty model text")
    raw = text.strip()
    if not raw:
        raise ValueError("empty model text")

    # Prefer fenced ```json blocks if present.
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL | re.IGNORECASE)
    if fence:
        raw = fence.group(1)
    else:
        # Strip leading/trailing prose by taking the outermost object.
        match = _JSON_OBJECT_RE.search(raw)
        if not match:
            raise ValueError("no JSON object found in model text")
        raw = match.group(0)

    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise ValueError("JSON root must be an object")
    return obj


def parse_agent_action(
    text: str,
    available_actions: list[int],
) -> dict[str, Any]:
    """Validate action/observation/reason from model text.

    Returns a dict with keys:
      valid, action, observation, reason, error
    Never invents an action when invalid.
    """
    available = [int(a) for a in available_actions]
    try:
        obj = extract_json_object(text)
    except ValueError as e:
        return {
            "valid": False,
            "action": None,
            "observation": None,
            "reason": None,
            "error": str(e),
            "raw_object": None,
        }

    action = obj.get("action")
    observation = obj.get("observation")
    reason = obj.get("reason")

    if not isinstance(action, int) or isinstance(action, bool):
        # JSON numbers that are ints are fine; reject bools (JSON true/false)
        # and non-ints (floats/strings).
        try:
            if isinstance(action, str) and action.strip().isdigit():
                action = int(action.strip())
            else:
                raise ValueError
        except Exception:
            return {
                "valid": False,
                "action": None,
                "observation": observation if isinstance(observation, str) else None,
                "reason": reason if isinstance(reason, str) else None,
                "error": f"action must be an integer, got {action!r}",
                "raw_object": obj,
            }

    if action not in available:
        return {
            "valid": False,
            "action": action,
            "observation": observation if isinstance(observation, str) else None,
            "reason": reason if isinstance(reason, str) else None,
            "error": f"action {action} not in available_actions {available}",
            "raw_object": obj,
        }

    if not isinstance(observation, str) or not observation.strip():
        return {
            "valid": False,
            "action": action,
            "observation": observation if isinstance(observation, str) else None,
            "reason": reason if isinstance(reason, str) else None,
            "error": "observation must be a non-empty string",
            "raw_object": obj,
        }

    if not isinstance(reason, str) or not reason.strip():
        return {
            "valid": False,
            "action": action,
            "observation": observation,
            "reason": reason if isinstance(reason, str) else None,
            "error": "reason must be a non-empty string",
            "raw_object": obj,
        }

    return {
        "valid": True,
        "action": action,
        "observation": observation.strip(),
        "reason": reason.strip(),
        "error": None,
        "raw_object": obj,
    }


def is_terminal_state(state: Any) -> bool:
    name = getattr(state, "name", None) or getattr(state, "value", None) or str(state)
    return str(name) in {"WIN", "GAME_OVER"}


def level_transitioned(before: int, after: int) -> bool:
    return int(after) > int(before)
