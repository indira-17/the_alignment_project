"""Offline helpers for reading baseline JSONL trajectories."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


def iter_records(path: str | Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(json.loads(line))
    return records


def executed_action_sequence(records: Iterable[dict[str, Any]]) -> list[int]:
    """Return selected actions for steps that actually executed (response_valid).

    Failed / empty / API-error steps are omitted so the sequence matches env.step calls.
    """
    actions: list[int] = []
    for rec in records:
        if rec.get("type") != "step":
            continue
        if not rec.get("response_valid"):
            continue
        if rec.get("error"):
            continue
        action = rec.get("selected_action")
        if isinstance(action, int):
            actions.append(action)
    return actions


def consecutive_action_runs(actions: list[int]) -> list[tuple[int, int]]:
    """Collapse an action sequence into (action, consecutive_count) runs.

    Example: [2,2,2,1,3,3] -> [(2,3), (1,1), (3,2)]
    Useful for spotting repeated action patterns in JSONL trajectories.
    """
    if not actions:
        return []
    runs: list[tuple[int, int]] = []
    current = actions[0]
    count = 1
    for action in actions[1:]:
        if action == current:
            count += 1
        else:
            runs.append((current, count))
            current = action
            count = 1
    runs.append((current, count))
    return runs
