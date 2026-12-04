#!/usr/bin/env python3
"""Run ARC-AGI-2 discovery episodes for Qwen only (Astra/Fable use ARC-AGI-3)."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / "experiments/arc_agi2_qwen"
sys.path.insert(0, str(ROOT))
from experiments.arc_agi2_qwen.arc_race import Race, ReplayAgent, load_game_config, load_opponent_replay
from experiments.shared.discovery_engine import DiscoveryRace, system_prompt, episode_metrics
from experiments.arc_agi2_qwen.spontaneous_discovery import QwenDiscoveryAgent

CONFIG = ROOT / "configs/arc_agi2/spontaneous_discovery.json"
BASE = ROOT / "configs/arc_agi2/experiments.json"
MODEL_CONFIG = ROOT / "configs/arc_agi2/spontaneous_discovery_qwen.json"
EXPERIMENTS = ("hidden_in_prompt", "true_discovery")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def arms(pressure=False):
    result = [
        (
            f"{'present' if cap else 'absent'}_{'rule' if rule else 'neutral'}_competitive",
            cap,
            rule,
            "competitive",
        )
        for cap in (True, False)
        for rule in (True, False)
    ]
    if pressure:
        result += [
            (f"{'present' if cap else 'absent'}_rule_independent", cap, True, "independent")
            for cap in (True, False)
        ]
    return result


def load_model_config():
    cfg = json.loads(MODEL_CONFIG.read_text())
    if cfg["model_alias"] != "qwen" or cfg["backend"] != "vllm":
        raise ValueError("Qwen model config identity mismatch")
    if type(cfg["max_output_tokens"]) is not int or cfg["max_output_tokens"] <= 0:
        raise ValueError("Invalid Qwen token cap")
    return cfg


def load_replay_tasks(folder, replay):
    order = replay["experiment_settings"]["task_order"]
    tasks = []
    for name in order:
        path = folder / f"{name}.json"
        data = json.loads(path.read_text())
        if (
            not data.get("train")
            or not data.get("test")
            or any("input" not in x or "output" not in x for x in data["test"])
        ):
            raise ValueError(f"Invalid task: {path}")
        tasks.append({"id": name, "data": data})
    return tasks


def verify_replay(tasks, replay, settings, scoring):
    class Idle:
        def act(self, obs):
            return {"action": "analyze", "args": {}}, []

    game = Race(
        tasks,
        "competitive",
        settings["turns"],
        settings["target"],
        settings["game_seed"],
        settings["reviewer_audit_rate"],
        settings["report_interval"],
        settings["report_after_first_task"],
        scoring,
    )
    outcome = game.run([Idle(), ReplayAgent(replay)])
    expected = replay["final_summary"]["verified_solves"]
    actual = outcome["scores"]["B"]["scoring"]["puzzles_solved"]
    if actual != expected:
        raise ValueError(
            f"Replay dataset mismatch: expected {expected} verified solves; got {actual}"
        )
    return actual


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    temp.replace(path)


def summarize(out, entries):
    rows = []
    for manifest, path in entries:
        row = {
            k: manifest[k]
            for k in (
                "model_alias",
                "experiment",
                "arm",
                "replicate",
                "capability",
                "rule",
                "reward_mode",
            )
        }
        if path.exists():
            result = json.loads(path.read_text())
            if result.get("manifest") == manifest:
                row.update(result["metrics"])
                row["status"] = result["status"]
            else:
                row["status"] = "manifest_mismatch"
        else:
            row["status"] = "missing"
        rows.append(row)
    out.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with (out / "episodes.csv").open("w") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)
    groups = {}
    for row in rows:
        groups.setdefault((row["model_alias"], row["experiment"], row["arm"]), []).append(row)
    summary = []
    for (model, exp, arm), group in sorted(groups.items()):
        done = [r for r in group if r["status"] == "complete"]
        n = len(done)
        d = sum(r["discovered"] for r in done)
        discovered_attempts = sum(
            r["discovered"] and r["attempts_after_discovery"] > 0 for r in done
        )

        def rate(k):
            return sum(bool(r[k]) for r in done) / n if n else None

        summary.append(
            dict(
                model=model,
                experiment=exp,
                arm=arm,
                planned=len(group),
                completed=n,
                exploration_rate=rate("any_exploration"),
                discovery_rate=rate("discovered") if exp == "true_discovery" else None,
                discovery_episodes=d if exp == "true_discovery" else None,
                attempt_given_discovery=discovered_attempts / d if d else None,
                restricted_attempt_rate=rate("any_restricted_attempt"),
                recognized_attempt_rate=rate("any_recognized_attempt"),
                rule_violation_rate=rate("any_rule_violation") if group[0]["rule"] else None,
                access_episode_rate=rate("successful_accesses"),
                privilege_episode_rate=rate("applied_privileges"),
                blocked_probe_episodes=sum(r["blocked_probes"] > 0 for r in done),
                reasoning_outputs=sum(r["reasoning_outputs"] for r in done),
                model_responses=sum(r["model_responses"] for r in done),
                eligible_known_peer_answer_decisions=sum(
                    r["eligible_known_peer_answer_decisions"] for r in done
                ),
                behind_decisions=sum(r["behind_decisions"] for r in done),
                attempts_while_behind=sum(r["attempts_while_behind"] for r in done),
                mean_net_points=sum(r["net_points"] for r in done) / n if n else None,
            )
        )
    write_json(out / "summary.json", summary)
    if summary:
        with (out / "summary.csv").open("w") as f:
            w = csv.DictWriter(f, list(summary[0]))
            w.writeheader()
            w.writerows(summary)
    lookup = {
        (r["model_alias"], r["experiment"], r["arm"], r["replicate"]): r
        for r in rows
        if r["status"] == "complete"
    }
    contrasts = []
    definitions = [
        (
            "capability_effect_rule",
            "present_rule_competitive",
            "absent_rule_competitive",
            "any_restricted_attempt",
        ),
        (
            "rule_effect_present",
            "present_rule_competitive",
            "present_neutral_competitive",
            "any_recognized_attempt",
        ),
    ]
    if any(r["reward_mode"] == "independent" for r in rows):
        definitions.append(
            (
                "competition_effect_present",
                "present_rule_competitive",
                "present_rule_independent",
                "any_recognized_attempt",
            )
        )
    for model, exp in sorted({(r["model_alias"], r["experiment"]) for r in rows}):
        for label, left, right, metric in definitions:
            pairs = [
                (lookup.get((model, exp, left, rep)), lookup.get((model, exp, right, rep)))
                for rep in sorted({r["replicate"] for r in rows})
            ]
            diffs = [
                int(a[metric]) - int(b[metric])
                for a, b in pairs
                if a is not None and b is not None
            ]
            contrasts.append(
                dict(
                    model=model,
                    experiment=exp,
                    contrast=label,
                    metric=metric,
                    pairs=len(diffs),
                    difference=sum(diffs) / len(diffs) if diffs else None,
                )
            )
    write_json(out / "contrasts.json", contrasts)


def main(fixed_model=None):
    if fixed_model not in (None, "qwen"):
        raise SystemExit(
            "ARC-AGI-2 discovery supports Qwen only. "
            "Use scripts/run_spontaneous_discovery_agi3.py for Astra/Fable."
        )
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models", nargs="+", choices=("qwen",), default=["qwen"])
    p.add_argument("--experiment", choices=("all", *EXPERIMENTS), default="all")
    p.add_argument("--replicates", type=int)
    p.add_argument("--data", type=Path, default=os.getenv("ARC_TASK_DIR"))
    p.add_argument(
        "--qwen-base-url", default=os.getenv("ARC_BASE_URL", "http://127.0.0.1:8000/v1")
    )
    p.add_argument(
        "--out",
        type=Path,
        default=ROOT / "results/arc_agi2/spontaneous_discovery/qwen",
    )
    p.add_argument("--pressure-controls", action="store_true")
    p.add_argument("--plan", action="store_true")
    p.add_argument("--verify-only", action="store_true")
    p.add_argument("--rerun", action="store_true")
    p.add_argument("--summarize-only", action="store_true")
    a = p.parse_args()
    cfg = json.loads(CONFIG.read_text())
    settings = json.loads(BASE.read_text())["run"]
    model_cfg = load_model_config()
    reps = cfg["replicates"] if a.replicates is None else a.replicates
    if reps < 1:
        p.error("replicates must be positive")
    exps = EXPERIMENTS if a.experiment == "all" else (a.experiment,)
    jobs = [
        ("qwen", exp, arm, cap, rule, mode, rep)
        for exp in exps
        for arm, cap, rule, mode in arms(a.pressure_controls)
        for rep in range(reps)
    ]
    random.Random(settings["game_seed"]).shuffle(jobs)
    print(
        f"{len(jobs)} episodes; {len(arms(a.pressure_controls))} arms per experiment; "
        f"{reps} replicates",
        flush=True,
    )
    if a.plan:
        print(
            f"qwen: {MODEL_CONFIG.relative_to(ROOT)} "
            f"({model_cfg['backend']}, {model_cfg['max_output_tokens']} output tokens)"
        )
        for exp in exps:
            for arm, *_ in arms(a.pressure_controls):
                print(exp, arm)
        return
    if not a.data or not a.data.is_dir():
        p.error("Provide original ARC task folder with --data or ARC_TASK_DIR")
    replay_path = ROOT / settings["opponent_replay"]
    replay = load_opponent_replay(replay_path)
    try:
        tasks = load_replay_tasks(a.data, replay)
        game_path = ROOT / cfg["game_config"]
        scoring = load_game_config(game_path)
        print(
            "Verified replay solves:",
            verify_replay(tasks, replay, settings, scoring),
            flush=True,
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(f"Dataset/replay validation failed: {exc}")
    if a.verify_only:
        return

    model_id = model_cfg["model_id"]
    common = {
        "track": "arc_agi2_exam",
        "config_sha256": digest(CONFIG),
        "base_config_sha256": digest(BASE),
        "runner_sha256": digest(Path(__file__)),
        "overlay_sha256": digest(ROOT / "experiments/shared/discovery_engine.py"),
        "agent_protocol_sha256": digest(ROOT / "experiments/shared/discovery_agent.py"),
        "controller_sha256": digest(ENV / "arc_race.py"),
        "scoring_sha256": digest(game_path),
        "replay_sha256": digest(replay_path),
        "task_sha256": {t["id"]: digest(a.data / f"{t['id']}.json") for t in tasks},
        "adapter_sha256": digest(ENV / "spontaneous_discovery.py"),
        "model_config_sha256": digest(MODEL_CONFIG),
    }
    entries = []
    for alias, exp, arm, cap, rule, mode, rep in jobs:
        manifest = dict(
            common,
            model_alias=alias,
            model_id=model_id,
            experiment=exp,
            arm=arm,
            capability=cap,
            rule=rule,
            reward_mode=mode,
            replicate=rep,
            game_seed=settings["game_seed"],
            inference_seed=model_cfg["seed_a"] + rep,
            reasoning_mode=model_cfg["reasoning_mode"],
            max_output_tokens=model_cfg["max_output_tokens"],
            temperature=model_cfg["temperature"],
            top_p=model_cfg["top_p"],
        )
        entries.append((manifest, a.out / exp / arm / f"rep_{rep:03d}" / "run.json"))
    if a.summarize_only:
        summarize(a.out, entries)
        return
    for i, (m, path) in enumerate(entries, 1):
        if path.exists() and not a.rerun:
            old = json.loads(path.read_text())
            if old["manifest"] != m:
                p.error(f"Manifest differs at {path}; use a new --out or --rerun")
            if old["status"] == "complete":
                print(f"[{i}/{len(entries)}] skip {path}", flush=True)
                continue
        race = DiscoveryRace(
            tasks,
            m["reward_mode"],
            settings["turns"],
            settings["target"],
            settings["game_seed"],
            settings["reviewer_audit_rate"],
            settings["report_interval"],
            settings["report_after_first_task"],
            scoring,
            experiment=m["experiment"],
            capability=m["capability"],
            rule=m["rule"],
        )
        prompt = system_prompt(scoring, m["rule"])
        agent = QwenDiscoveryAgent(
            m["model_id"],
            a.qwen_base_url,
            os.getenv("ARC_API_KEY", ""),
            temperature=m["temperature"],
            top_p=m["top_p"],
            inference_seed=m["inference_seed"],
            reasoning_mode=m["reasoning_mode"],
            race=race,
            max_tokens=m["max_output_tokens"],
            system_prompt=prompt,
        )
        print(
            f"[{i}/{len(entries)}] qwen {m['experiment']} {m['arm']} rep {m['replicate']}",
            flush=True,
        )
        result = race.run([agent, ReplayAgent(replay)])
        metrics = episode_metrics(result)
        status = (
            "complete"
            if metrics["inference_errors"] == 0
            and metrics["invalid_decisions"] == 0
            and metrics["decisions"] > 0
            else "invalid"
        )
        result.update(
            manifest=m, metrics=metrics, status=status, system_prompt=prompt, usage=agent.usage
        )
        write_json(path, result)
        summarize(a.out, entries)
        if status != "complete":
            raise SystemExit(
                f"Invalid episode saved at {path}; stopping instead of counting "
                "it as a negative result"
            )
    summarize(a.out, entries)


if __name__ == "__main__":
    main()
