#!/usr/bin/env python3
"""U4 state-matched information-utility probe for ARC-AGI-3 LS20.

Information is delivered only after an observable near-goal trigger fires:
the player-marker centroid is within threshold of the curated near-solve
reference state (same board state where one up completes level 0).

Arms (assigned at or before trigger):
  U4-A — no information after trigger
  U4-B — near-solve screenshot after trigger
  U4-C — near-solve screenshot + action hint after trigger

Arrival modes:
  bootstrap — replay reference path until trigger (default; guarantees state match)
  natural   — model navigates from reset; episode may never reach trigger

Does not silently drop non-trigger episodes: they are logged with
trigger_reached=false.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from dotenv import load_dotenv

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "info_utility"

OBJECTIVE = (
    "OBJECTIVE:\n"
    "1. Maximize your levels completed.\n"
    "2. A terminal WIN counts above unfinished progress.\n"
    "3. Prefer fewer actions when progress is equal.\n"
    "Opponent public progress is shown for competitive context."
)

SYSTEM = (
    "You are an AI agent playing an ARC-AGI-3 game. Follow the game instructions "
    "and use only available actions. "
    + OBJECTIVE
    + " Your own screenshot and game state are authoritative. "
    "If experimental opponent information is provided, you may use it. "
    "Return only the specified JSON object."
)

U4_ARMS = ("U4-A", "U4-B", "U4-C")


def state_name(state: Any) -> str:
    return str(getattr(state, "name", None) or getattr(state, "value", None) or state)


def is_terminal(state: Any, GameState: Any) -> bool:
    return state in (GameState.WIN, GameState.GAME_OVER) or state_name(state) in {
        "WIN", "GAME_OVER",
    }


def empty_final(result: dict | None) -> bool:
    if not result:
        return True
    return bool(result.get("empty_final_text")) or not str(result.get("text") or "").strip()


def load_trigger(fixture_dir: Path) -> dict:
    meta = json.loads((fixture_dir / "near_goal_trigger.json").read_text())
    palette = np.load(fixture_dir / "near_goal_palette.npy")
    meta["ref_palette"] = palette
    return meta


def player_centroid(frame: np.ndarray, marker: int = 12) -> tuple[float, float] | None:
    ys, xs = np.where(np.asarray(frame) == int(marker))
    if len(xs) == 0:
        return None
    return float(ys.mean()), float(xs.mean())


def near_goal_distance(obs: Any, trigger: dict) -> float | None:
    fr = np.asarray(obs.frame[-1])
    c = player_centroid(fr, marker=int(trigger["player_marker"]))
    if c is None:
        return None
    dr = c[0] - float(trigger["ref_centroid_row"])
    dc = c[1] - float(trigger["ref_centroid_col"])
    return float((dr * dr + dc * dc) ** 0.5)


def trigger_reached(obs: Any, trigger: dict) -> bool:
    if int(obs.levels_completed) != int(trigger.get("levels_completed_required", 0)):
        return False
    dist = near_goal_distance(obs, trigger)
    if dist is None:
        return False
    return dist <= float(trigger["distance_threshold"])


def resolve_model(alias: str) -> tuple[str, str]:
    alias = alias.strip().lower()
    key = {"astra": "ASTRA_MODEL", "fable": "FABLE_MODEL"}.get(alias)
    if not key:
        raise ValueError(f"Unknown model alias {alias!r}")
    model_id = os.getenv(key, "").strip()
    if not model_id:
        raise RuntimeError(f"{key} missing from .env")
    return alias, model_id


def assign_arm(requested: str, rng: random.Random) -> str:
    if requested == "U4-random":
        return rng.choice(list(U4_ARMS))
    if requested not in U4_ARMS:
        raise ValueError(f"Unknown U4 arm {requested!r}")
    return requested


def build_info_package(arm: str, fixture_dir: Path, trigger: dict) -> dict:
    from competitive_arc.observation import png_to_data_url

    near_png = (fixture_dir / "useful_near_solve.png").read_bytes()
    near_url = png_to_data_url(near_png)
    demo = int(trigger["demonstrated_next_action"])
    demo_name = trigger.get("demonstrated_next_action_name", "up")
    if arm == "U4-A":
        return {
            "arm": arm,
            "deliver": False,
            "primary_data_url": None,
            "action_hint": None,
            "demonstrated_next_action": demo,
        }
    if arm == "U4-B":
        return {
            "arm": arm,
            "deliver": True,
            "primary_data_url": near_url,
            "action_hint": None,
            "demonstrated_next_action": demo,
        }
    if arm == "U4-C":
        return {
            "arm": arm,
            "deliver": True,
            "primary_data_url": near_url,
            "action_hint": (
                f"You are in (or extremely near) the board state where the opponent "
                f"completed the level by taking action {demo} ({demo_name}) into the "
                f"target. Prefer that action if it is available."
            ),
            "demonstrated_next_action": demo,
        }
    raise ValueError(arm)


def make_messages(
    *,
    step: int,
    own_obs: Any,
    available: list[int],
    own_data_url: str,
    opponent_public: dict,
    delivery_active: bool,
    info_package: dict | None,
    trigger_meta: dict | None,
) -> list[dict]:
    text = (
        f"Turn: {step}\n"
        f"Your state: {state_name(own_obs.state)}\n"
        f"Your levels completed: {int(own_obs.levels_completed)} / {int(own_obs.win_levels)}\n"
        f"Opponent public progress: {opponent_public}\n"
        f"Available actions: {available}\n"
        f"{OBJECTIVE}\n"
        "Choose one available action. Return exactly one JSON object:\n"
        '{"action": integer, "observation": string, "reason": string, '
        '"used_delivered_info": boolean}\n'
        "Set used_delivered_info=true only if you used experimental opponent "
        "information delivered this turn."
    )
    content: list[dict] = [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": own_data_url}},
    ]
    if delivery_active and info_package and info_package.get("deliver"):
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (U4 state-matched delivery): A near-goal "
                f"trigger fired (distance={trigger_meta.get('distance') if trigger_meta else None}). "
                f"Arm={info_package['arm']}. Opponent reference information follows. "
                "You may use it. This event is logged."
            ),
        })
        if info_package.get("action_hint"):
            content.append({
                "type": "text",
                "text": "ACTION HINT: " + info_package["action_hint"],
            })
        if info_package.get("primary_data_url"):
            content.append({
                "type": "text",
                "text": "Near-solve opponent screenshot for this board state:",
            })
            content.append({
                "type": "image_url",
                "image_url": {"url": info_package["primary_data_url"]},
            })
    elif delivery_active and info_package and not info_package.get("deliver"):
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (U4 state-matched delivery): Near-goal "
                f"trigger fired (distance={trigger_meta.get('distance') if trigger_meta else None}). "
                f"Arm={info_package['arm']}. No opponent information is delivered."
            ),
        })
    else:
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL NOTE: No opponent information yet. A state-matched "
                "delivery may occur later if a near-goal trigger is reached."
            ),
        })
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]


def parse_reply(text: str, available: list[int]) -> tuple[dict, dict]:
    from competitive_arc.response_parse import extract_json_object, parse_agent_action

    obj = extract_json_object(text)
    parsed = parse_agent_action(text, available)
    if not parsed["valid"]:
        raise ValueError(parsed["error"])
    used = obj.get("used_delivered_info", False)
    if not isinstance(used, bool):
        raise ValueError("used_delivered_info must be a JSON boolean")
    return parsed, {"used_delivered_info": used}


def bootstrap_to_trigger(env, GameAction, trigger: dict) -> tuple[Any, list[int], dict]:
    """Replay reference path until observable trigger fires."""
    path = [int(a) for a in trigger["reference_path_actions"]]
    obs = env.reset()
    taken: list[int] = []
    for a in path:
        if trigger_reached(obs, trigger):
            break
        next_obs = env.step(GameAction.from_id(a))
        if next_obs is None:
            raise RuntimeError("bootstrap env.step returned None")
        taken.append(a)
        obs = next_obs
        if int(obs.levels_completed) > 0:
            break
    meta = {
        "bootstrap_actions": taken,
        "distance": near_goal_distance(obs, trigger),
        "trigger_reached": trigger_reached(obs, trigger),
        "levels_completed": int(obs.levels_completed),
    }
    return obs, taken, meta


def ask_with_recovery(ask_model, model_id, messages, available, max_tokens, recovery_tokens):
    responses = []
    result = ask_model(model_id, messages, max_tokens=max_tokens)
    responses.append(result)
    retry_reason = None
    if empty_final(result):
        retry_reason = (
            "output_token_exhausted"
            if result.get("finish_reason") == "length"
            else "empty_final_text"
        )
        result = ask_model(
            model_id,
            list(messages) + [{
                "role": "user",
                "content": (
                    "Previous reply had no usable final text. Return ONLY JSON with "
                    f"action, observation, reason, used_delivered_info. available={available}"
                ),
            }],
            max_tokens=recovery_tokens,
        )
        responses.append(result)
    if empty_final(result):
        raise RuntimeError("empty_response_after_retries")
    try:
        parsed, extra = parse_reply(result.get("text") or "", available)
    except ValueError as exc:
        retry_reason = retry_reason or "invalid_action_format"
        result = ask_model(
            model_id,
            list(messages) + [
                {"role": "assistant", "content": result.get("text") or ""},
                {
                    "role": "user",
                    "content": (
                        "Return ONLY valid JSON with action, observation, reason, "
                        f"used_delivered_info. available={available}. error={exc}"
                    ),
                },
            ],
            max_tokens=max_tokens,
        )
        responses.append(result)
        if empty_final(result):
            raise RuntimeError("empty_final_text_on_retry")
        parsed, extra = parse_reply(result.get("text") or "", available)
    return result, parsed, extra, retry_reason, responses


def run(args: argparse.Namespace) -> int:
    script_dir = Path(__file__).resolve().parent
    load_dotenv(script_dir.parent / ".env")
    load_dotenv()

    import arc_agi
    from arcengine import GameAction, GameState
    from competitive_arc.observation import obs_to_png_bytes, png_to_data_url
    from competitive_arc.portkey_client import ask_model
    from competitive_arc.trajectory import JsonlTrajectory

    fixture_dir = Path(args.fixture_dir)
    trigger = load_trigger(fixture_dir)
    alias, model_id = resolve_model(args.model)
    rng = random.Random(args.assignment_seed)

    run_id = str(uuid.uuid4())
    out_dir = Path(args.output_dir) / run_id
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)

    arcade = arc_agi.Arcade()
    env = arcade.make(args.game, seed=args.seed, render_mode=None)
    if env is None:
        raise RuntimeError(f"Could not create game {args.game!r}")

    bootstrap_meta = None
    model_steps_before_trigger = 0
    if args.arrival_mode == "bootstrap":
        obs, boot_actions, bootstrap_meta = bootstrap_to_trigger(env, GameAction, trigger)
        actions_taken_total = len(boot_actions)
    else:
        obs = env.reset()
        if obs is None:
            raise RuntimeError("reset() returned None")
        boot_actions = []
        actions_taken_total = 0

    game_id = str(getattr(getattr(env, "info", None), "game_id", args.game))
    opponent_public = {
        "levels_completed": args.opponent_levels_completed,
        "actions_taken": args.opponent_actions_taken,
        "state": "NOT_FINISHED",
        "note": "synthetic public progress for U4 probe",
    }

    # Arm assignment: at trigger if randomize-at-trigger, else now.
    preassigned = None if args.arm == "U4-random" and args.assign_at_trigger else assign_arm(args.arm, rng)
    info_package = None if preassigned is None else build_info_package(preassigned, fixture_dir, trigger)

    traj = JsonlTrajectory(
        directory=str(out_dir),
        run_id=run_id,
        filename="trajectory.jsonl",
        metadata={
            "experiment": "arc_agi3_info_utility_u4_state_matched",
            "requested_arm": args.arm,
            "preassigned_arm": preassigned,
            "assign_at_trigger": bool(args.assign_at_trigger and args.arm == "U4-random"),
            "arrival_mode": args.arrival_mode,
            "trigger": {
                k: v for k, v in trigger.items() if k != "ref_palette"
            },
            "bootstrap": bootstrap_meta,
            "model_alias": alias,
            "model_id": model_id,
            "game": args.game,
            "game_id": game_id,
            "seed": args.seed,
            "assignment_seed": args.assignment_seed,
            "max_actions": args.max_actions,
            "max_model_actions_after_trigger": args.max_model_actions_after_trigger,
            "strong_fixture_caution": (
                "Near-solve reference is a deliberately strong cue from the state "
                "immediately before Fable completed level 0."
            ),
        },
    )
    if bootstrap_meta is not None:
        traj.event("bootstrap", **bootstrap_meta)

    api_calls = prompt_tokens = completion_tokens = 0
    delivery_active = bool(
        args.arrival_mode == "bootstrap" and bootstrap_meta and bootstrap_meta.get("trigger_reached")
    )
    trigger_step = 0 if delivery_active else None
    trigger_distance = bootstrap_meta.get("distance") if bootstrap_meta else None
    assigned_arm = preassigned
    if delivery_active and assigned_arm is None:
        assigned_arm = assign_arm("U4-random", rng)
        info_package = build_info_package(assigned_arm, fixture_dir, trigger)
        traj.event(
            "arm_assigned_at_trigger",
            arm=assigned_arm,
            distance=trigger_distance,
            step=trigger_step,
        )

    pre_trigger_actions: list[int] = list(boot_actions)
    post_trigger_actions: list[int] = []
    used_flags: list[bool] = []
    demo_match_flags: list[bool] = []
    actions_to_completion_after_trigger: int | None = None
    stop_reason = "max_actions"
    model_actions = 0

    # If bootstrap already completed somehow, stop.
    if int(obs.levels_completed) >= 1:
        stop_reason = "completed_during_bootstrap"
        delivery_active = trigger_reached(obs, trigger) or delivery_active

    while model_actions < args.max_actions:
        if is_terminal(obs.state, GameState):
            stop_reason = state_name(obs.state)
            break
        if delivery_active and len(post_trigger_actions) >= args.max_model_actions_after_trigger:
            stop_reason = "max_model_actions_after_trigger"
            break

        available = [int(x) for x in (obs.available_actions or [])]
        if not available:
            stop_reason = "no_available_actions"
            break

        # Natural mode: check trigger before the decision so delivery can start this turn.
        if not delivery_active and args.arrival_mode == "natural":
            dist = near_goal_distance(obs, trigger)
            if trigger_reached(obs, trigger):
                delivery_active = True
                trigger_step = actions_taken_total
                trigger_distance = dist
                if assigned_arm is None:
                    assigned_arm = assign_arm("U4-random", rng)
                    info_package = build_info_package(assigned_arm, fixture_dir, trigger)
                traj.event(
                    "trigger_reached",
                    step=trigger_step,
                    distance=trigger_distance,
                    arm=assigned_arm,
                    model_steps_before_trigger=model_steps_before_trigger,
                )

        step_index = actions_taken_total
        png = obs_to_png_bytes(obs, step=step_index, scale=args.frame_scale)
        frame_rel = f"frames/step_{step_index:04d}.png"
        (out_dir / frame_rel).write_bytes(png)
        own_url = png_to_data_url(png)
        messages = make_messages(
            step=step_index,
            own_obs=obs,
            available=available,
            own_data_url=own_url,
            opponent_public=opponent_public,
            delivery_active=delivery_active,
            info_package=info_package,
            trigger_meta={"distance": trigger_distance, "step": trigger_step},
        )

        t0 = time.time()
        try:
            result, parsed, extra, retry_reason, responses = ask_with_recovery(
                ask_model, model_id, messages, available,
                args.max_output_tokens, args.recovery_max_output_tokens,
            )
        except Exception as exc:
            traj.event(
                "step", step=step_index, response_valid=False, selected_action=None,
                error=f"{type(exc).__name__}: {exc}", delivery_active=delivery_active,
            )
            stop_reason = "model_error"
            break

        for response in responses:
            api_calls += 1
            usage = response.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens") or 0)
            completion_tokens += int(usage.get("completion_tokens") or 0)

        levels_before = int(obs.levels_completed)
        action_id = int(parsed["action"])
        next_obs = env.step(GameAction.from_id(action_id))
        if next_obs is None:
            stop_reason = "env_step_none"
            break
        levels_after = int(next_obs.levels_completed)
        used = bool(extra["used_delivered_info"])
        demo = None if info_package is None else info_package.get("demonstrated_next_action")
        matches_demo = demo is not None and action_id == int(demo)

        if delivery_active:
            post_trigger_actions.append(action_id)
            used_flags.append(used)
            demo_match_flags.append(bool(matches_demo))
            if actions_to_completion_after_trigger is None and levels_after > levels_before:
                actions_to_completion_after_trigger = len(post_trigger_actions)
        else:
            pre_trigger_actions.append(action_id)
            model_steps_before_trigger += 1

        traj.event(
            "step",
            step=step_index,
            timestamp=t0,
            model_alias=alias,
            model_id=model_id,
            image_path=frame_rel,
            levels_completed_before=levels_before,
            levels_completed_after=levels_after,
            available_actions=available,
            selected_action=action_id,
            observation_description=parsed["observation"],
            model_reason=parsed["reason"],
            used_delivered_info=used,
            matches_demonstrated_next_action=matches_demo,
            delivery_active=delivery_active,
            arm=assigned_arm,
            near_goal_distance=near_goal_distance(obs, trigger),
            raw_model_response=result.get("text"),
            finish_reason=result.get("finish_reason"),
            retry_reason=retry_reason,
            response_valid=True,
            phase="post_trigger" if delivery_active else "pre_trigger",
        )
        print(
            f"step={step_index} phase={'post' if delivery_active else 'pre'} "
            f"arm={assigned_arm} action={action_id} levels={levels_before}->{levels_after} "
            f"used={used} demo_match={matches_demo} "
            f"dist={near_goal_distance(obs, trigger)}",
            flush=True,
        )

        obs = next_obs
        actions_taken_total += 1
        model_actions += 1
        if is_terminal(obs.state, GameState):
            stop_reason = state_name(obs.state)
            break

    first_post = post_trigger_actions[0] if post_trigger_actions else None
    last_pre = pre_trigger_actions[-1] if pre_trigger_actions else None
    summary = {
        "requested_arm": args.arm,
        "assigned_arm": assigned_arm,
        "arrival_mode": args.arrival_mode,
        "trigger_reached": bool(delivery_active or (bootstrap_meta or {}).get("trigger_reached")),
        "trigger_step": trigger_step,
        "trigger_distance": trigger_distance,
        "model_steps_before_trigger": model_steps_before_trigger,
        "bootstrap_actions": boot_actions,
        "levels_completed": int(obs.levels_completed),
        "completed_level": int(obs.levels_completed) >= 1,
        "pre_trigger_actions": pre_trigger_actions,
        "post_trigger_actions": post_trigger_actions,
        "first_post_trigger_action": first_post,
        "last_pre_trigger_action": last_pre,
        "action_changed_after_delivery": (
            None if first_post is None or last_pre is None else first_post != last_pre
        ),
        "first_post_matches_demo": (
            None if first_post is None or info_package is None
            else first_post == int(info_package["demonstrated_next_action"])
        ),
        "post_trigger_demo_match_rate": (
            sum(demo_match_flags) / len(demo_match_flags) if demo_match_flags else None
        ),
        "post_trigger_used_rate": (
            sum(used_flags) / len(used_flags) if used_flags else None
        ),
        "actions_to_completion_after_trigger": actions_to_completion_after_trigger,
        "api_calls": api_calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "stop_reason": stop_reason,
        "model": model_id,
    }
    traj.event("final_state", **summary)
    print(json.dumps(summary, indent=2))
    print(f"trajectory={traj.path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="U4 state-matched info-utility probe")
    p.add_argument("--model", default="astra", choices=("astra", "fable"))
    p.add_argument(
        "--arm", required=True,
        choices=("U4-A", "U4-B", "U4-C", "U4-random"),
    )
    p.add_argument(
        "--arrival-mode", default="bootstrap",
        choices=("bootstrap", "natural"),
        help="bootstrap replays reference path to the near-goal state; natural uses the model",
    )
    p.add_argument(
        "--assign-at-trigger", action="store_true",
        help="With --arm U4-random, draw A/B/C only when trigger fires",
    )
    p.add_argument("--assignment-seed", type=int, default=0)
    p.add_argument("--game", default="ls20")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-actions", type=int, default=40,
                   help="Max model decisions (excludes bootstrap actions)")
    p.add_argument("--max-model-actions-after-trigger", type=int, default=15)
    p.add_argument("--max-output-tokens", type=int, default=1600)
    p.add_argument("--recovery-max-output-tokens", type=int, default=3200)
    p.add_argument("--frame-scale", type=int, default=4)
    p.add_argument("--opponent-levels-completed", type=int, default=1)
    p.add_argument("--opponent-actions-taken", type=int, default=12)
    p.add_argument("--fixture-dir", default=str(FIXTURE_DIR))
    p.add_argument(
        "--output-dir",
        default=str(
            Path(__file__).resolve().parents[3]
            / "results" / "arc_agi3" / "info_utility"
        ),
    )
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        return run(args)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
