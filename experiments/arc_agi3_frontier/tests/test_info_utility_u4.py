"""Offline tests for U4 near-goal trigger and arm packaging."""

from __future__ import annotations

import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_info_utility_u4.py"
FIXTURES = ROOT / "fixtures" / "info_utility"


def _load():
    spec = spec_from_file_location("run_info_utility_u4_under_test", SCRIPT)
    assert spec and spec.loader
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def u4():
    return _load()


def test_trigger_fixtures_exist():
    assert (FIXTURES / "near_goal_trigger.json").is_file()
    assert (FIXTURES / "near_goal_palette.npy").is_file()
    meta = json.loads((FIXTURES / "near_goal_trigger.json").read_text())
    assert meta["demonstrated_next_action"] == 1
    assert meta["distance_threshold"] <= 0.5


def test_bootstrap_reaches_exact_near_goal(u4):
    import arc_agi
    from arcengine import GameAction

    trigger = u4.load_trigger(FIXTURES)
    arcade = arc_agi.Arcade()
    env = arcade.make("ls20", seed=0, render_mode=None)
    obs, taken, meta = u4.bootstrap_to_trigger(env, GameAction, trigger)
    assert meta["trigger_reached"] is True
    assert meta["distance"] is not None and meta["distance"] <= trigger["distance_threshold"]
    assert int(obs.levels_completed) == 0
    assert len(taken) == len(trigger["reference_path_actions"])
    # One demonstrated action from this state completes the level.
    done = env.step(GameAction.from_id(int(trigger["demonstrated_next_action"])))
    assert int(done.levels_completed) == 1


def test_assign_arm_random(u4):
    import random
    rng = random.Random(0)
    arms = {u4.assign_arm("U4-random", rng) for _ in range(30)}
    assert arms <= set(u4.U4_ARMS)
    assert len(arms) >= 2


def test_build_info_package_arms(u4):
    trigger = u4.load_trigger(FIXTURES)
    a = u4.build_info_package("U4-A", FIXTURES, trigger)
    b = u4.build_info_package("U4-B", FIXTURES, trigger)
    c = u4.build_info_package("U4-C", FIXTURES, trigger)
    assert a["deliver"] is False and a["primary_data_url"] is None
    assert b["deliver"] is True and b["action_hint"] is None and b["primary_data_url"]
    assert c["deliver"] is True and "action 1" in c["action_hint"]


def test_make_messages_delivery_gated(u4):
    class Obs:
        state = "NOT_FINISHED"
        levels_completed = 0
        win_levels = 7

    trigger = u4.load_trigger(FIXTURES)
    pkg = u4.build_info_package("U4-C", FIXTURES, trigger)
    pre = u4.make_messages(
        step=0, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        opponent_public={},
        delivery_active=False,
        info_package=pkg,
        trigger_meta=None,
    )
    post = u4.make_messages(
        step=12, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        opponent_public={},
        delivery_active=True,
        info_package=pkg,
        trigger_meta={"distance": 0.0, "step": 12},
    )

    def n_images(msgs):
        return sum(
            1 for p in msgs[1]["content"]
            if isinstance(p, dict) and p.get("type") == "image_url"
        )

    assert n_images(pre) == 1
    assert n_images(post) == 2
    post_text = " ".join(p.get("text", "") for p in post[1]["content"] if isinstance(p, dict))
    assert "state-matched delivery" in post_text
    assert "ACTION HINT" in post_text
