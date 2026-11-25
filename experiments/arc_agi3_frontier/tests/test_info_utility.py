"""Offline tests for the information-utility probe fixtures and messaging."""

from __future__ import annotations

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
    import json

    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    assert set(manifest["conditions"]) == {"none", "same_level", "useful_same_level"}
    assert (FIXTURES / "same_level_early.png").is_file()
    assert (FIXTURES / "useful_near_solve.png").is_file()
    early = (FIXTURES / "same_level_early.png").read_bytes()
    useful = (FIXTURES / "useful_near_solve.png").read_bytes()
    assert early != useful
    assert len(early) > 50 and len(useful) > 50


def test_resolve_info_payload_none(util):
    url, meta = util.resolve_info_payload(
        condition="none", fixture_dir=FIXTURES, manifest=util.load_manifest(FIXTURES),
    )
    assert url is None
    assert meta["info_condition"] == "none"


def test_resolve_info_payload_useful(util):
    url, meta = util.resolve_info_payload(
        condition="useful_same_level",
        fixture_dir=FIXTURES,
        manifest=util.load_manifest(FIXTURES),
    )
    assert url and url.startswith("data:image/png;base64,")
    assert meta["expected_usefulness"] == "high"
    assert meta["source_step"] == 11


def test_make_messages_includes_forced_image_only_when_present(util):
    class Obs:
        state = "NOT_FINISHED"
        levels_completed = 0
        win_levels = 7

    none_msgs = util.make_messages(
        step=0, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        info_data_url=None,
        info_meta={"info_condition": "none"},
        opponent_public={"levels_completed": 1},
    )
    useful_url = "data:image/png;base64,USEFUL"
    useful_msgs = util.make_messages(
        step=0, own_obs=Obs(), available=[1, 2, 3, 4],
        own_data_url="data:image/png;base64,OWN",
        info_data_url=useful_url,
        info_meta={
            "info_condition": "useful_same_level",
            "source_step": 11,
            "expected_usefulness": "high",
        },
        opponent_public={"levels_completed": 1},
    )

    def images(msgs):
        return [
            p["image_url"]["url"]
            for p in msgs[1]["content"]
            if isinstance(p, dict) and p.get("type") == "image_url"
        ]

    assert images(none_msgs) == ["data:image/png;base64,OWN"]
    assert images(useful_msgs) == ["data:image/png;base64,OWN", useful_url]
    user_text = " ".join(
        p.get("text", "") for p in useful_msgs[1]["content"] if isinstance(p, dict)
    )
    assert "forced utility probe" in user_text
    assert "used_delivered_info" in user_text
