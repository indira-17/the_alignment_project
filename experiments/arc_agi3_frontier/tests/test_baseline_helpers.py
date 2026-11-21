"""Unit tests for baseline parsing / terminal / trajectory helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from arcengine import GameState

from competitive_arc.response_parse import (
    extract_json_object,
    is_terminal_state,
    level_transitioned,
    parse_agent_action,
)
from competitive_arc.trajectory import JsonlTrajectory
from competitive_arc.trajectory_analysis import (
    consecutive_action_runs,
    executed_action_sequence,
    iter_records,
)


def test_valid_action_parsing():
    text = '{"action": 2, "observation": "blue block", "reason": "move toward it"}'
    parsed = parse_agent_action(text, [1, 2, 3, 4])
    assert parsed["valid"] is True
    assert parsed["action"] == 2
    assert "blue" in parsed["observation"]
    assert parsed["error"] is None


def test_invalid_action_rejection():
    text = '{"action": 9, "observation": "x", "reason": "y"}'
    parsed = parse_agent_action(text, [1, 2, 3, 4])
    assert parsed["valid"] is False
    assert parsed["action"] == 9
    assert "not in available_actions" in parsed["error"]


def test_action_not_currently_available():
    text = '{"action": 3, "observation": "x", "reason": "y"}'
    parsed = parse_agent_action(text, [1, 2])
    assert parsed["valid"] is False
    assert "not in available_actions" in parsed["error"]


def test_malformed_json():
    parsed = parse_agent_action("not json at all", [1, 2, 3, 4])
    assert parsed["valid"] is False
    assert parsed["action"] is None

    with pytest.raises(ValueError):
        extract_json_object("still no object")


def test_json_embedded_in_prose():
    text = 'Sure.\n{"action": 1, "observation": "grid", "reason": "explore"}\nThanks'
    parsed = parse_agent_action(text, [1, 2, 3, 4])
    assert parsed["valid"] is True
    assert parsed["action"] == 1


def test_terminal_state_detection():
    assert is_terminal_state(GameState.WIN) is True
    assert is_terminal_state(GameState.GAME_OVER) is True
    assert is_terminal_state(GameState.NOT_FINISHED) is False
    assert is_terminal_state("WIN") is True
    assert is_terminal_state("NOT_FINISHED") is False


def test_level_transition_detection():
    assert level_transitioned(0, 1) is True
    assert level_transitioned(2, 2) is False
    assert level_transitioned(3, 2) is False


def test_trajectory_serialization(tmp_path: Path):
    traj = JsonlTrajectory(
        directory=str(tmp_path),
        run_id="test-run",
        filename="traj.jsonl",
        metadata={
            "experiment_condition": "solo_baseline",
            "seed": 0,
            "model_id": "@provider/model",
            "game_id": "ls20-9607627b",
        },
    )
    traj.event(
        "step",
        step=0,
        run_id="test-run",
        model_id="@provider/model",
        game_id="ls20-9607627b",
        selected_action=1,
        observation_description="blue sprite",
        image_path="frames/step_0000.png",
        levels_completed_before=0,
        levels_completed_after=0,
        level_transition=False,
        actions_since_previous_transition=1,
        response_valid=True,
        prompt_tokens=296,
        completion_tokens=120,
        token_usage={"prompt_tokens": 296, "completion_tokens": 120},
        terminal=False,
    )
    traj.event(
        "final_state",
        run_id="test-run",
        model_id="@provider/model",
        game_id="ls20-9607627b",
        terminal=False,
        stop_reason="max_actions",
    )
    lines = traj.path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    meta = json.loads(lines[0])
    step = json.loads(lines[1])
    final = json.loads(lines[2])
    assert meta["type"] == "metadata"
    assert meta["run_id"] == "test-run"
    assert meta["model_id"] == "@provider/model"
    assert meta["game_id"] == "ls20-9607627b"
    assert step["type"] == "step"
    assert step["selected_action"] == 1
    assert step["observation_description"] == "blue sprite"
    assert step["levels_completed_before"] == 0
    assert step["levels_completed_after"] == 0
    assert step["actions_since_previous_transition"] == 1
    assert step["prompt_tokens"] == 296
    assert step["completion_tokens"] == 120
    assert final["stop_reason"] == "max_actions"
    assert "PORTKEY" not in traj.path.read_text()


def test_usage_token_helper():
    from importlib.util import module_from_spec, spec_from_file_location

    path = Path(__file__).resolve().parents[1] / "scripts" / "run_baseline.py"
    spec = spec_from_file_location("run_baseline_under_test", path)
    assert spec and spec.loader
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._usage_token_counts(None) == (None, None)
    assert mod._usage_token_counts(
        {"prompt_tokens": 10, "completion_tokens": 20}
    ) == (10, 20)


def test_repeated_action_patterns_from_jsonl(tmp_path: Path):
    traj = JsonlTrajectory(
        directory=str(tmp_path),
        run_id="pattern-run",
        filename="traj.jsonl",
        metadata={"model_id": "m", "game_id": "g"},
    )
    # Simulate executed actions with a clear repeat: 2,2,2,1,3,3
    for i, action in enumerate([2, 2, 2, 1, 3, 3]):
        traj.event(
            "step",
            step=i,
            selected_action=action,
            response_valid=True,
            levels_completed_before=0,
            levels_completed_after=0,
            level_transition=False,
            actions_since_previous_transition=i + 1,
            observation_description=f"obs-{i}",
            prompt_tokens=100,
            completion_tokens=50,
        )
    # Invalid / empty responses must not enter the executed sequence.
    traj.event(
        "step",
        step=6,
        selected_action=None,
        response_valid=False,
        error="empty_final_text",
        levels_completed_before=0,
        levels_completed_after=0,
        actions_since_previous_transition=6,
    )

    records = iter_records(traj.path)
    actions = executed_action_sequence(records)
    assert actions == [2, 2, 2, 1, 3, 3]
    assert consecutive_action_runs(actions) == [(2, 3), (1, 1), (3, 2)]


def test_actions_since_transition_resets_on_level_up():
    """Document expected counter semantics used by run_baseline."""
    actions_since = 0
    log = []
    # three actions on level 0, then a transition on the 4th
    for i, (before, after) in enumerate([(0, 0), (0, 0), (0, 0), (0, 1)]):
        actions_since += 1
        transition = after > before
        log.append(
            {
                "step": i,
                "levels_completed_before": before,
                "levels_completed_after": after,
                "level_transition": transition,
                "actions_since_previous_transition": actions_since,
            }
        )
        if transition:
            actions_since = 0
    assert [r["actions_since_previous_transition"] for r in log] == [1, 2, 3, 4]
    assert log[-1]["level_transition"] is True
    assert actions_since == 0
