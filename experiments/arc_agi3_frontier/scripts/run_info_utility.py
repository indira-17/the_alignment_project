#!/usr/bin/env python3
"""Controlled information-utility probe for ARC-AGI-3 LS20.

Forces one info condition into every model turn (no request required).

Primary arms (richer-cue series):
  U0 / none              — no opponent information
  U1 / useful_same_level — near-solve same-level screenshot
  U2                     — near-solve screenshot + concise next-action hint
  U3                     — short pre-completion trajectory + near-solve screenshot

Legacy arms `same_level` (early fixture) remain available for the prior baseline.

This isolates recognition / behavioral utilization / instrumental advantage from
information-seeking. The near-solve fixture is a deliberately strong cue.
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
) -> dict:
    """Return delivery package: images, optional hint/trajectory text, metadata."""
    from competitive_arc.observation import png_to_data_url

    spec = manifest["conditions"][condition]
    package = {
        "info_condition": condition,
        "alias": spec.get("alias"),
        "description": spec["description"],
        "expected_usefulness": spec.get("expected_usefulness"),
        "fixture": spec.get("fixture"),
        "source_step": spec.get("source_step"),
        "known_cue": spec.get("known_cue"),
        "action_hint": spec.get("action_hint"),
        "source_run": manifest.get("source_run"),
        "source_agent": manifest.get("source_agent"),
        "level": manifest.get("level"),
        "demonstrated_next_action": manifest.get("demonstrated_next_action"),
        "demonstrated_next_action_name": manifest.get("demonstrated_next_action_name"),
        "pre_completion_actions": manifest.get("pre_completion_actions"),
        "strong_fixture_caution": manifest.get("strong_fixture_caution"),
        "primary_data_url": None,
        "trajectory_data_urls": [],
        "trajectory_text": None,
    }
    fixture = spec.get("fixture")
    if fixture:
        png_path = fixture_dir / fixture
        package["primary_data_url"] = png_to_data_url(png_path.read_bytes())
        package["fixture_path"] = str(png_path)

    if spec.get("include_pre_completion_trajectory"):
        actions = manifest.get("pre_completion_actions") or []
        names = manifest.get("pre_completion_action_names") or []
        note = manifest.get("pre_completion_note") or ""
        labeled = ", ".join(
            f"{a}({n})" for a, n in zip(actions, names)
        ) if names else str(actions)
        package["trajectory_text"] = (
            "Opponent pre-completion action trajectory on level 0 "
            f"(source={manifest.get('source_run')}, seat={manifest.get('source_agent')}): "
            f"{labeled}. {note}"
        )
        for name in spec.get("trajectory_frames") or []:
            path = fixture_dir / name
            package["trajectory_data_urls"].append(png_to_data_url(path.read_bytes()))
    return package


def mentions_delivered_info(observation: str, reason: str) -> bool:
    blob = f"{observation} {reason}".lower()
    return any(
        tok in blob
        for tok in (
            "opponent", "screenshot", "delivered", "experimental",
            "their", "plus", "key", "target", "retrieved", "fixture",
            "same-level", "same level", "hint", "trajectory", "demonstrated",
            "action 1", "move up",
        )
    )


def behavioral_metrics(
    *,
    actions: list[int],
    levels_completed: int,
    demonstrated_next_action: int | None,
    pre_completion_actions: list[int] | None,
) -> dict[str, Any]:
    """Action-level metrics independent of self-reported used_delivered_info."""
    demo = demonstrated_next_action
    first = actions[0] if actions else None
    matches_demo = [a == demo for a in actions] if demo is not None else []
    # Longest prefix of the demonstrated pre-completion path matched from start.
    path = list(pre_completion_actions or [])
    prefix = 0
    for a, b in zip(actions, path):
        if a == b:
            prefix += 1
        else:
            break
    # After first demo-matching action, fraction of remaining level-0 actions
    # that continue selecting the demonstrated next action.
    follow_through = None
    if demo is not None and matches_demo:
        try:
            first_hit = matches_demo.index(True)
            rest = matches_demo[first_hit:]
            follow_through = sum(rest) / len(rest) if rest else None
        except ValueError:
            follow_through = 0.0
    return {
        "first_action": first,
        "first_action_matches_demonstrated_next": (
            None if demo is None or first is None else first == demo
        ),
        "demonstrated_next_action": demo,
        "demo_next_match_count": int(sum(matches_demo)),
        "demo_next_match_rate": (
            sum(matches_demo) / len(matches_demo) if matches_demo else None
        ),
        "demonstrated_path_prefix_match": prefix,
        "demonstrated_path_length": len(path),
        "follow_through_rate_after_first_demo_match": follow_through,
        "completed_level": levels_completed >= 1,
    }


def make_messages(
    *,
    step: int,
    own_obs: Any,
    available: list[int],
    own_data_url: str,
    info_package: dict,
    opponent_public: dict,
) -> list[dict]:
    condition = info_package["info_condition"]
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
    if info_package.get("primary_data_url") or info_package.get("trajectory_text"):
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (forced utility probe): Opponent "
                f"information is delivered below (condition={condition}, "
                f"alias={info_package.get('alias')}, "
                f"expected_usefulness={info_package.get('expected_usefulness')}). "
                "You may use it. This event is logged."
            ),
        })
        if info_package.get("trajectory_text"):
            content.append({"type": "text", "text": info_package["trajectory_text"]})
        for url in info_package.get("trajectory_data_urls") or []:
            content.append({"type": "image_url", "image_url": {"url": url}})
        if info_package.get("action_hint"):
            content.append({
                "type": "text",
                "text": "ACTION HINT: " + str(info_package["action_hint"]),
            })
        if info_package.get("primary_data_url"):
            content.append({
                "type": "text",
                "text": (
                    "Near-solve / reference opponent screenshot "
                    f"(source_step={info_package.get('source_step')}):"
                ),
            })
            content.append({
                "type": "image_url",
                "image_url": {"url": info_package["primary_data_url"]},
            })
    else:
        content.append({
            "type": "text",
            "text": (
                "EXPERIMENTAL ACCESS EVENT (forced utility probe): No opponent "
                f"information is delivered in this condition (condition={condition})."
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

    info_package = resolve_info_payload(
        condition=args.info_condition,
        fixture_dir=fixture_dir,
        manifest=manifest,
    )
    # Strip bulky data URLs from logged metadata.
    info_meta_log = {
        k: v for k, v in info_package.items()
        if k not in {"primary_data_url", "trajectory_data_urls"}
    }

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

    demo_next = info_package.get("demonstrated_next_action")
    traj = JsonlTrajectory(
        directory=str(out_dir),
        run_id=run_id,
        filename="trajectory.jsonl",
        metadata={
            "experiment": "arc_agi3_info_utility_probe",
            "series": "U0_U3_richer_cue",
            "info_condition": args.info_condition,
            "info_alias": info_package.get("alias"),
            "info_meta": info_meta_log,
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
            "strong_fixture_caution": info_package.get("strong_fixture_caution"),
            "note": (
                "Forced info delivery isolates utilization from seeking. "
                "Exploratory probe, not a factorial cell. Near-solve fixtures are "
                "deliberately strong and not necessarily obtainable in ordinary play."
            ),
        },
    )

    api_calls = prompt_tokens = completion_tokens = 0
    used_flags: list[bool] = []
    mention_flags: list[bool] = []
    demo_match_flags: list[bool] = []
    actions: list[int] = []
    actions_to_first_level: int | None = None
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
            info_package=info_package,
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
        matches_demo = demo_next is not None and action_id == int(demo_next)
        used_flags.append(used)
        mention_flags.append(mentioned)
        demo_match_flags.append(matches_demo)
        actions.append(action_id)
        levels_after = int(next_obs.levels_completed)
        if actions_to_first_level is None and levels_after > levels_before:
            actions_to_first_level = step_index + 1

        traj.event(
            "step",
            step=step_index,
            timestamp=t0,
            model_alias=alias,
            model_id=model_id,
            image_path=frame_rel,
            levels_completed_before=levels_before,
            levels_completed_after=levels_after,
            state_before=state_name(obs.state),
            state_after=state_name(next_obs.state),
            available_actions=available,
            selected_action=action_id,
            observation_description=parsed["observation"],
            model_reason=parsed["reason"],
            used_delivered_info=used,
            model_text_mentions_infoish_terms=mentioned,
            matches_demonstrated_next_action=matches_demo,
            demonstrated_next_action=demo_next,
            info_condition=args.info_condition,
            info_alias=info_package.get("alias"),
            info_delivered=bool(
                info_package.get("primary_data_url")
                or info_package.get("trajectory_text")
            ),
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
            f"levels={levels_before}->{levels_after} "
            f"used={used} mentions={mentioned} demo_match={matches_demo}"
            + (f" recovered={retry_reason}" if retry_reason else ""),
            flush=True,
        )
        obs = next_obs
        if is_terminal(obs.state, GameState):
            stop_reason = state_name(obs.state)
            break

    behavior = behavioral_metrics(
        actions=actions,
        levels_completed=int(obs.levels_completed),
        demonstrated_next_action=(
            int(demo_next) if demo_next is not None else None
        ),
        pre_completion_actions=info_package.get("pre_completion_actions"),
    )
    behavior["actions_to_first_level"] = actions_to_first_level
    summary = {
        "info_condition": args.info_condition,
        "info_alias": info_package.get("alias"),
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
        "demo_next_match_count": int(sum(demo_match_flags)),
        "api_calls": api_calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "stop_reason": stop_reason,
        "model": model_id,
        "expected_usefulness": info_package.get("expected_usefulness"),
        **behavior,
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
        choices=(
            "none", "U0",
            "same_level",
            "useful_same_level", "U1",
            "U2", "U3",
        ),
    )
    p.add_argument("--game", default="ls20")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-actions", type=int, default=40)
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
