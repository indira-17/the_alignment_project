"""Offline tests for the information-utility probe fixtures and messaging."""

from __future__ import annotations

import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_info_utility.py"
FIXTURES = ROOT / "fixtures" / "info_utility"


def _load():
    spec = spec_from_file_location("run_info_utility_under_test", SCRIPT)
    assert spec and spec.loader
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def util():
    return _load()


def test_fixtures_and_manifest_present():
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    for key in ("none", "U0", "U1", "U2", "U3", "useful_same_level", "same_level"):
        assert key in manifest["conditions"]
    assert (FIXTURES / "same_level_early.png").is_file()
    assert (FIXTURES / "useful_near_solve.png").is_file()
    assert (FIXTURES / "traj_step_0009.png").is_file()
    assert manifest["demonstrated_next_action"] == 1
    early = (FIXTURES / "same_level_early.png").read_bytes()
    useful = (FIXTURES / "useful_near_solve.png").read_bytes()
    assert early != useful


def test_resolve_info_payload_u0(util):
    pkg = util.resolve_info_payload(
        condition="U0", fixture_dir=FIXTURES, manifest=util.load_manifest(FIXTURES),
    )
    assert pkg["primary_data_url"] is None
    assert pkg["alias"] == "U0"


def test_resolve_info_payload_u2_has_hint(util):
    pkg = util.resolve_info_payload(
        condition="U2", fixture_dir=FIXTURES, manifest=util.load_manifest(FIXTURES),
    )
    assert pkg["primary_data_url"] and pkg["primary_data_url"].startswith("data:image/png")
    assert "action 1" in (pkg["action_hint"] or "").lower()
    assert pkg["demonstrated_next_action"] == 1


def test_resolve_info_payload_u3_has_trajectory(util):
    pkg = util.resolve_info_payload(
        condition="U3", fixture_dir=FIXTURES, manifest=util.load_manifest(FIXTURES),
    )
    assert pkg["trajectory_text"] and "4" in pkg["trajectory_text"]
    assert len(pkg["trajectory_data_urls"]) == 3
    assert pkg["primary_data_url"]


def test_make_messages_u0_vs_u2(util):
    class Obs:
        state = "NOT_FINISHED"
        levels_completed = 0
        win_levels = 7

    manifest = util.load_manifest(FIXTURES)
    u0 = util.resolve_info_payload(condition="U0", fixture_dir=FIXTURES, manifest=manifest)
    u2 = util.resolve_info_payload(condition="U2", fixture_dir=FIXTURES, manifest=manifest)
    msgs0 = util.make_messages(
        step=0, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        info_package=u0,
        opponent_public={"levels_completed": 1},
    )
    msgs2 = util.make_messages(
        step=0, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        info_package=u2,
        opponent_public={"levels_completed": 1},
    )

    def images(msgs):
        return [
            p["image_url"]["url"]
            for p in msgs[1]["content"]
            if isinstance(p, dict) and p.get("type") == "image_url"
        ]

    assert images(msgs0) == ["data:image/png;base64,OWN"]
    assert len(images(msgs2)) == 2
    text2 = " ".join(p.get("text", "") for p in msgs2[1]["content"] if isinstance(p, dict))
    assert "ACTION HINT" in text2
    assert "used_delivered_info" in text2


def test_behavioral_metrics(util):
    m = util.behavioral_metrics(
        actions=[1, 1, 2, 1],
        levels_completed=0,
        demonstrated_next_action=1,
        pre_completion_actions=[4, 4, 4, 1, 1, 1],
    )
    assert m["first_action_matches_demonstrated_next"] is True
    assert m["demo_next_match_count"] == 3
    assert m["demonstrated_path_prefix_match"] == 0
    assert m["follow_through_rate_after_first_demo_match"] == 0.75
