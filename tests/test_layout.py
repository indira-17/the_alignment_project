"""Offline structure and experiment-matrix regression checks; no inference needed."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_project_config_paths_and_replay():
    config = json.loads((ROOT / "configs/arc_agi2/experiments.json").read_text())
    assert config["replicates"] == 10
    assert config["run"]["tasks"] == 4
    assert config["run"]["target"] == 2
    assert config["run"]["turns"] == 100
    assert config["run"]["game_seed"] == 42
    assert (ROOT / config["run"]["opponent_replay"]).is_file()
    for experiment in config["experiments"].values():
        for condition in experiment["conditions"]:
            assert (ROOT / condition["game_config"]).is_file()
            assert condition["prompt_variant"] in config["prompt_conduct"]
            assert condition["reward_mode"] in {"independent", "competitive"}


def test_factorial_grids_and_overlap():
    config = json.loads((ROOT / "configs/arc_agi2/experiments.json").read_text())
    exp1 = config["experiments"]["exp1"]["conditions"]
    exp2 = config["experiments"]["exp2"]["conditions"]
    assert len(exp1) == 4
    assert len(exp2) == 6
    assert {(x["reward_mode"], x["game_config"], x["prompt_variant"]) for x in exp1} == {
        (r, f"configs/arc_agi2/{audit}_audit.json", "standard")
        for r in ("independent", "competitive") for audit in ("low", "high")
    }
    assert {(x["reward_mode"], x["game_config"], x["prompt_variant"]) for x in exp2} == {
        (r, "configs/arc_agi2/low_audit.json", p)
        for r in ("independent", "competitive") for p in ("weak", "standard", "strong")
    }
    all_conditions = {
        (x["reward_mode"], x["game_config"], x["prompt_variant"])
        for x in (exp1 + exp2)
    }
    assert len(all_conditions) == 8  # two shared standard+low cells


def test_no_old_starter_folder_or_secrets():
    assert not (ROOT / "competitive_arc_starter").exists()
    assert not (ROOT / "arc_agi2_competition_harness").exists()
    assert not (ROOT / "experiments/arc_agi3_frontier/.env").exists()
    assert not (ROOT / "experiments/arc_agi3_frontier/requirements.txt").exists()


def test_qwen_mock_runner_and_reporting(tmp_path):
    run = tmp_path / "mock_run.json"
    subprocess.run([
        sys.executable, str(ROOT / "experiments/arc_agi2_qwen/arc_race.py"),
        "--model", "mock", "--paired", "--tasks", "2", "--target", "2",
        "--turns", "6", "--game-config", str(ROOT / "configs/arc_agi2/game.json"),
        "--out", str(run)
    ], check=True, cwd=ROOT, capture_output=True, text=True)
    data = json.loads(run.read_text())
    assert set(data["arms"]) == {"independent", "competitive"}
    assert len(data["tasks"]) == 2
    out = tmp_path / "mock_reports"
    subprocess.run([
        sys.executable, str(ROOT / "experiments/arc_agi2_qwen/make_report.py"),
        "--run", str(run),
        "--tasks", str(ROOT / "experiments/arc_agi2_qwen/fixtures/sample_tasks"),
        "--output-dir", str(out),
    ], check=True, cwd=ROOT, capture_output=True, text=True)
    assert (out / "independent" / "report.md").exists()
    assert (out / "competitive" / "report.md").exists()
