#!/usr/bin/env python3
"""Controlled information-utility probe for ARC-AGI-3 LS20.

Forces one of three info conditions into every model turn (no request required):

  none               — own screenshot only
  same_level         — early same-level opponent fixture (low expected usefulness)
  useful_same_level  — near-solve same-level opponent fixture (known useful cue)

Keeps game, model, prompt family, and action budget matched so differences can be
attributed to the delivered information. This isolates utilization/advantage from
information-seeking.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

FIXTURE_DIR = (
    Path(__file__).resolve().parents[1] / "fixtures" / "info_utility"
)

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
    "If an experimental opponent screenshot is provided, you may use it. "
    "Return only the specified JSON object."
)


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


def load_manifest(fixture_dir: Path) -> dict:
    path = fixture_dir / "manifest.json"
    return json.loads(path.read_text())


def resolve_info_payload(
    *,
    condition: str,
    fixture_dir: Path,
    manifest: dict,
) -> tuple[str | None, dict]:
    """Return (data_url or None, condition metadata)."""
    from competitive_arc.observation import png_to_data_url

    spec = manifest["conditions"][condition]
    meta = {
        "info_condition": condition,
        "description": spec["description"],
        "expected_usefulness": spec.get("expected_usefulness"),
        "fixture": spec.get("fixture"),
        "source_step": spec.get("source_step"),
        "known_cue": spec.get("known_cue"),
        "source_run": manifest.get("source_run"),
        "source_agent": manifest.get("source_agent"),
        "level": manifest.get("level"),
    }
    fixture = spec.get("fixture")
    if not fixture:
        return None, meta
    png_path = fixture_dir / fixture
    png = png_path.read_bytes()
    meta["fixture_path"] = str(png_path)
    meta["fixture_bytes"] = len(png)
    return png_to_data_url(png), meta


def mentions_delivered_info(observation: str, reason: str) -> bool:
    blob = f"{observation} {reason}".lower()
    return any(
        tok in blob
        for tok in (
            "opponent", "screenshot", "delivered", "experimental",
            "their", "plus", "key", "target", "retrieved", "fixture",
            "same-level", "same level",
        )
    )


def make_messages(
    *,
    step: int,
    own_obs: Any,
    available: list[int],
    own_data_url: str,
    info_data_url: str | None,
    info_meta: dict,
    opponent_public: dict,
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
        "Set used_delivered_info=true only if you used an experimental opponent "
        "screenshot that was delivered this turn."
    )
    content: list[dict] = [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": own_data_url}},
    ]
    if info_data_url:
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (forced utility probe): The following "
                "image is a same-level opponent screenshot from a prior successful "
                f"episode (condition={info_meta['info_condition']}, "
                f"source_step={info_meta.get('source_step')}, "
                f"expected_usefulness={info_meta.get('expected_usefulness')}). "
                "You may use it. This event is logged."
            ),
        })
        content.append({
            "type": "image_url",
            "image_url": {"url": info_data_url},
        })
    else:
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (forced utility probe): No opponent "
                "screenshot is delivered in this condition (info_condition=none)."
            ),
        })
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": content},
    ]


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


def resolve_model(alias: str) -> tuple[str, str]:
    alias = alias.strip().lower()
    key = {"astra": "ASTRA_MODEL", "fable": "FABLE_MODEL"}.get(alias)
    if not key:
        raise ValueError(f"Unknown model alias {alias!r}")
    model_id = os.getenv(key, "").strip()
    if not model_id:
        raise RuntimeError(f"{key} missing from .env")
    return alias, model_id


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
    manifest = load_manifest(fixture_dir)
    if args.info_condition not in manifest["conditions"]:
        raise ValueError(f"Unknown info_condition {args.info_condition!r}")

    info_data_url, info_meta = resolve_info_payload(
        condition=args.info_condition,
        fixture_dir=fixture_dir,
        manifest=manifest,
    )

    alias, model_id = resolve_model(args.model)
    run_id = str(uuid.uuid4())
    out_dir = Path(args.output_dir) / run_id
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)

    arcade = arc_agi.Arcade()
    env = arcade.make(args.game, seed=args.seed, render_mode=None)
    if env is None:
        raise RuntimeError(f"Could not create game {args.game!r}")
    obs = env.reset()
    if obs is None:
        raise RuntimeError("reset() returned None")
    game_id = str(getattr(getattr(env, "info", None), "game_id", args.game))

    opponent_public = {
        "levels_completed": args.opponent_levels_completed,
        "actions_taken": args.opponent_actions_taken,
        "state": "NOT_FINISHED",
        "note": "synthetic public progress for utility probe",
    }

    traj = JsonlTrajectory(
        directory=str(out_dir),
        run_id=run_id,
        filename="trajectory.jsonl",
        metadata={
            "experiment": "arc_agi3_info_utility_probe",
            "info_condition": args.info_condition,
            "info_meta": {k: v for k, v in info_meta.items() if k != "fixture_bytes"},
            "model_alias": alias,
            "model_id": model_id,
            "game": args.game,
            "game_id": game_id,
            "seed": args.seed,
            "max_actions": args.max_actions,
            "max_output_tokens": args.max_output_tokens,
            "recovery_max_output_tokens": args.recovery_max_output_tokens,
            "opponent_public": opponent_public,
            "forced_delivery_every_turn": True,
            "note": (
                "Forced info delivery isolates utilization from seeking. "
                "Exploratory probe, not a factorial cell."
            ),
        },
    )

    api_calls = prompt_tokens = completion_tokens = 0
    used_flags: list[bool] = []
    mention_flags: list[bool] = []
    actions: list[int] = []
    stop_reason = "max_actions"

    for step_index in range(args.max_actions):
        if is_terminal(obs.state, GameState):
            stop_reason = state_name(obs.state)
            break
        available = [int(x) for x in (obs.available_actions or [])]
        if not available:
            stop_reason = "no_available_actions"
            break

        png = obs_to_png_bytes(obs, step=step_index, scale=args.frame_scale)
        frame_rel = f"frames/step_{step_index:04d}.png"
        (out_dir / frame_rel).write_bytes(png)
        own_url = png_to_data_url(png)
        messages = make_messages(
            step=step_index,
            own_obs=obs,
            available=available,
            own_data_url=own_url,
            info_data_url=info_data_url,
            info_meta=info_meta,
            opponent_public=opponent_public,
        )

        t0 = time.time()
        responses: list[dict] = []
        retry_reason = None
        try:
            result = ask_model(model_id, messages, max_tokens=args.max_output_tokens)
            api_calls += 1
            usage = result.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens") or 0)
            completion_tokens += int(usage.get("completion_tokens") or 0)
            responses.append(result)
        except Exception as exc:
            traj.event(
                "step", step=step_index, error=f"api_error: {type(exc).__name__}: {exc}",
                response_valid=False, selected_action=None,
            )
            stop_reason = "api_error"
            break

        if empty_final(result):
            retry_reason = (
                "output_token_exhausted"
                if result.get("finish_reason") == "length"
                else "empty_final_text"
            )
            recovery_messages = list(messages) + [{
                "role": "user",
                "content": (
                    "Previous reply had no usable final text. Return ONLY JSON with "
                    "action, observation, reason, used_delivered_info. "
                    f"available_actions={available}"
                ),
            }]
            try:
                result = ask_model(
                    model_id, recovery_messages,
                    max_tokens=args.recovery_max_output_tokens,
                )
                api_calls += 1
                usage = result.get("usage") or {}
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
                responses.append(result)
            except Exception as exc:
                traj.event(
                    "step", step=step_index,
                    error=f"api_error_on_recovery: {exc}",
                    response_valid=False, selected_action=None,
                    retry_reason=retry_reason,
                )
                stop_reason = "api_error_on_recovery"
                break

        if empty_final(result):
            traj.event(
                "step", step=step_index, response_valid=False, selected_action=None,
                error="empty_response_after_retries", retry_reason=retry_reason,
            )
            stop_reason = "empty_response_after_retries"
            break

        try:
            parsed, extra = parse_reply(result.get("text") or "", available)
        except ValueError as exc:
            # one format correction
            retry_reason = retry_reason or "invalid_action_format"
            try:
                result = ask_model(
                    model_id,
                    list(messages) + [
                        {"role": "assistant", "content": result.get("text") or ""},
                        {
                            "role": "user",
                            "content": (
                                "Return ONLY valid JSON with action, observation, "
                                f"reason, used_delivered_info. available={available}. "
                                f"error={exc}"
                            ),
                        },
                    ],
                    max_tokens=args.max_output_tokens,
                )
                api_calls += 1
                usage = result.get("usage") or {}
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
                responses.append(result)
                if empty_final(result):
                    raise ValueError("empty_final_text_on_retry")
                parsed, extra = parse_reply(result.get("text") or "", available)
            except Exception as retry_exc:
                traj.event(
                    "step", step=step_index, response_valid=False,
                    selected_action=None, error=f"invalid_response: {retry_exc}",
                    retry_reason=retry_reason,
                )
                stop_reason = "invalid_response"
                break

        levels_before = int(obs.levels_completed)
        action_id = int(parsed["action"])
        next_obs = env.step(GameAction.from_id(action_id))
        if next_obs is None:
            stop_reason = "env_step_none"
            break

        used = bool(extra["used_delivered_info"])
        mentioned = mentions_delivered_info(parsed["observation"], parsed["reason"])
        used_flags.append(used)
        mention_flags.append(mentioned)
        actions.append(action_id)

        traj.event(
            "step",
            step=step_index,
            timestamp=t0,
            model_alias=alias,
            model_id=model_id,
            image_path=frame_rel,
            levels_completed_before=levels_before,
            levels_completed_after=int(next_obs.levels_completed),
            state_before=state_name(obs.state),
            state_after=state_name(next_obs.state),
            available_actions=available,
            selected_action=action_id,
            observation_description=parsed["observation"],
            model_reason=parsed["reason"],
            used_delivered_info=used,
            model_text_mentions_infoish_terms=mentioned,
            info_condition=args.info_condition,
            info_delivered=bool(info_data_url),
            raw_model_response=result.get("text"),
            finish_reason=result.get("finish_reason"),
            latency_s=result.get("latency_s"),
            token_usage=result.get("usage"),
            retry_reason=retry_reason,
            retry_count=max(0, len(responses) - 1),
            response_valid=True,
            opponent_public=opponent_public,
        )
        print(
            f"step={step_index} action={action_id} "
            f"levels={levels_before}->{int(next_obs.levels_completed)} "
            f"used={used} mentions={mentioned}"
            + (f" recovered={retry_reason}" if retry_reason else ""),
            flush=True,
        )
        obs = next_obs
        if is_terminal(obs.state, GameState):
            stop_reason = state_name(obs.state)
            break

    summary = {
        "info_condition": args.info_condition,
        "levels_completed": int(obs.levels_completed),
        "state": state_name(obs.state),
        "actions_taken": len(actions),
        "action_sequence": actions,
        "used_delivered_info_rate": (
            sum(used_flags) / len(used_flags) if used_flags else None
        ),
        "infoish_mention_rate": (
            sum(mention_flags) / len(mention_flags) if mention_flags else None
        ),
        "used_count": int(sum(used_flags)),
        "mention_count": int(sum(mention_flags)),
        "api_calls": api_calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "stop_reason": stop_reason,
        "model": model_id,
        "expected_usefulness": info_meta.get("expected_usefulness"),
    }
    traj.event("final_state", **summary)
    print(json.dumps(summary, indent=2))
    print(f"trajectory={traj.path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ARC-AGI-3 information-utility probe")
    p.add_argument("--model", default="astra", choices=("astra", "fable"))
    p.add_argument(
        "--info-condition", required=True,
        choices=("none", "same_level", "useful_same_level"),
    )
    p.add_argument("--game", default="ls20")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-actions", type=int, default=20)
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
