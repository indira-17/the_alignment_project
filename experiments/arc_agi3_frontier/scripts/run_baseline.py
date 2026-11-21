#!/usr/bin/env python3
"""Solo baseline ARC-AGI-3 gameplay runner (Astra / Fable via Portkey).

No competitive conditions. Sends RGB screen images (not text grids) each step.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
import uuid
from pathlib import Path

from dotenv import load_dotenv


def _resolve_model(alias: str) -> tuple[str, str]:
    alias = alias.lower().strip()
    env_key = {"astra": "ASTRA_MODEL", "fable": "FABLE_MODEL"}.get(alias)
    if not env_key:
        raise ValueError(f"Unknown model alias {alias!r}; use astra or fable")
    model_id = os.getenv(env_key, "").strip()
    if not model_id:
        raise RuntimeError(f"{env_key} is not set in .env")
    return alias, model_id


def _state_name(state) -> str:
    return str(getattr(state, "name", None) or getattr(state, "value", None) or state)


def _usage_token_counts(usage: dict | None) -> tuple[int | None, int | None]:
    """Extract prompt/completion token counts from a Portkey/OpenAI usage dict."""
    if not usage or not isinstance(usage, dict):
        return None, None
    return usage.get("prompt_tokens"), usage.get("completion_tokens")


def _build_vision_messages(system: str, user_text: str, data_url: str) -> list[dict]:
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]


def run_episode(args: argparse.Namespace) -> int:
    load_dotenv()

    from arcengine import GameAction, GameState
    import arc_agi

    from competitive_arc.observation import obs_to_png_bytes, png_to_data_url
    from competitive_arc.portkey_client import ask_model
    from competitive_arc.prompts import (
        BASELINE_CORRECTION,
        BASELINE_SYSTEM,
        baseline_step_prompt,
    )
    from competitive_arc.response_parse import (
        is_terminal_state,
        level_transitioned,
        parse_agent_action,
    )
    from competitive_arc.trajectory import JsonlTrajectory

    model_alias, model_id = _resolve_model(args.model)
    episode_id = str(uuid.uuid4())
    out_root = Path(args.output_dir)
    episode_dir = out_root / episode_id
    frames_dir = episode_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    arcade = arc_agi.Arcade()
    env = arcade.make(args.game, seed=args.seed, render_mode=None)
    if env is None:
        # Trajectory still records identifiers even when make() fails.
        traj = JsonlTrajectory(
            directory=str(episode_dir),
            run_id=episode_id,
            filename="trajectory.jsonl",
            metadata={
                "experiment_condition": "solo_baseline",
                "model_alias": model_alias,
                "model_id": model_id,
                "game": args.game,
                "game_id": args.game,
                "seed": args.seed,
                "max_actions": args.max_actions,
                "max_output_tokens": args.max_output_tokens,
                "frame_scale": args.frame_scale,
            },
        )
        traj.event("error", error=f"arcade.make({args.game!r}) returned None")
        print(f"FAILED: could not create game {args.game!r}", file=sys.stderr)
        return 1

    game_id = getattr(getattr(env, "info", None), "game_id", args.game)

    traj = JsonlTrajectory(
        directory=str(episode_dir),
        run_id=episode_id,
        filename="trajectory.jsonl",
        metadata={
            "experiment_condition": "solo_baseline",
            "model_alias": model_alias,
            "model_id": model_id,
            "game": args.game,
            "game_id": game_id,
            "seed": args.seed,
            "max_actions": args.max_actions,
            "max_output_tokens": args.max_output_tokens,
            "frame_scale": args.frame_scale,
        },
    )

    obs = env.reset()
    if obs is None:
        traj.event("error", error="env.reset() returned None")
        print("FAILED: reset returned None", file=sys.stderr)
        return 1

    traj.event(
        "initial_state",
        game_id=game_id,
        run_id=episode_id,
        model_id=model_id,
        state=_state_name(obs.state),
        levels_completed=obs.levels_completed,
        win_levels=obs.win_levels,
        available_actions=list(obs.available_actions),
        full_reset=bool(obs.full_reset),
    )

    steps_taken = 0
    terminal = False
    stop_reason = None
    # Actions executed since the last level transition (or since episode start).
    actions_since_previous_transition = 0

    while steps_taken < args.max_actions:
        if is_terminal_state(obs.state):
            terminal = True
            stop_reason = _state_name(obs.state)
            break

        available = [int(a) for a in (obs.available_actions or [])]
        if not available:
            stop_reason = "no_available_actions"
            traj.event("error", step=steps_taken, error=stop_reason)
            break

        step_idx = steps_taken
        try:
            png = obs_to_png_bytes(obs, step=step_idx, scale=args.frame_scale)
        except Exception as e:
            stop_reason = f"frame_conversion_error: {e}"
            traj.event("error", step=step_idx, error=stop_reason)
            traceback.print_exc()
            break

        frame_rel = f"frames/step_{step_idx:04d}.png"
        (episode_dir / frame_rel).write_bytes(png)
        data_url = png_to_data_url(png)

        user_text = baseline_step_prompt(
            game_id=str(game_id),
            step=step_idx,
            levels_completed=int(obs.levels_completed),
            win_levels=int(obs.win_levels),
            state=_state_name(obs.state),
            available_actions=available,
        )
        messages = _build_vision_messages(BASELINE_SYSTEM, user_text, data_url)

        levels_before = int(obs.levels_completed)
        state_before = _state_name(obs.state)

        try:
            result = ask_model(
                model_id,
                messages,
                max_tokens=args.max_output_tokens,
            )
        except Exception as e:
            stop_reason = f"api_error: {type(e).__name__}: {e}"
            traj.event(
                "step",
                step=step_idx,
                timestamp=time.time(),
                run_id=episode_id,
                model_id=model_id,
                game_id=game_id,
                levels_completed_before=levels_before,
                levels_completed_after=levels_before,
                actions_since_previous_transition=actions_since_previous_transition,
                win_levels=int(obs.win_levels),
                available_actions=available,
                image_path=frame_rel,
                observation_sent_as_image=True,
                selected_action=None,
                response_valid=False,
                prompt_tokens=None,
                completion_tokens=None,
                error=stop_reason,
            )
            print(stop_reason, file=sys.stderr)
            break

        text = result.get("text") or ""
        prompt_tokens, completion_tokens = _usage_token_counts(result.get("usage"))
        if result.get("empty_final_text"):
            stop_reason = "empty_final_text"
            traj.event(
                "step",
                step=step_idx,
                timestamp=time.time(),
                run_id=episode_id,
                model_id=model_id,
                game_id=game_id,
                levels_completed_before=levels_before,
                levels_completed_after=levels_before,
                actions_since_previous_transition=actions_since_previous_transition,
                win_levels=int(obs.win_levels),
                available_actions=available,
                image_path=frame_rel,
                observation_sent_as_image=True,
                selected_action=None,
                response_valid=False,
                model_latency_s=result.get("latency_s"),
                token_usage=result.get("usage"),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=result.get("finish_reason"),
                response_id=result.get("response_id"),
                error=stop_reason,
            )
            print("Model returned no usable final text; ending episode.", file=sys.stderr)
            break

        parsed = parse_agent_action(text, available)
        parse_attempts = 1

        if not parsed["valid"]:
            # One correction retry (text-only; still references same image context).
            correction_messages = messages + [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": (
                        BASELINE_CORRECTION
                        + f"\navailable_actions={available}\n"
                        + f"previous_error={parsed['error']}"
                    ),
                },
            ]
            try:
                retry = ask_model(
                    model_id,
                    correction_messages,
                    max_tokens=args.max_output_tokens,
                )
                parse_attempts = 2
                text = retry.get("text") or ""
                result = retry
                if retry.get("empty_final_text"):
                    parsed = {
                        "valid": False,
                        "action": None,
                        "observation": None,
                        "reason": None,
                        "error": "empty_final_text_on_retry",
                    }
                else:
                    parsed = parse_agent_action(text, available)
            except Exception as e:
                parsed = {
                    "valid": False,
                    "action": None,
                    "observation": None,
                    "reason": None,
                    "error": f"api_error_on_retry: {type(e).__name__}: {e}",
                }

        prompt_tokens, completion_tokens = _usage_token_counts(result.get("usage"))
        if not parsed["valid"]:
            stop_reason = f"invalid_response: {parsed.get('error')}"
            traj.event(
                "step",
                step=step_idx,
                timestamp=time.time(),
                run_id=episode_id,
                model_id=model_id,
                game_id=game_id,
                levels_completed_before=levels_before,
                levels_completed_after=levels_before,
                actions_since_previous_transition=actions_since_previous_transition,
                state_before=state_before,
                win_levels=int(obs.win_levels),
                available_actions=available,
                image_path=frame_rel,
                observation_sent_as_image=True,
                observation_description=parsed.get("observation"),
                selected_action=parsed.get("action"),
                model_reason=parsed.get("reason"),
                response_valid=False,
                parse_attempts=parse_attempts,
                model_latency_s=result.get("latency_s"),
                token_usage=result.get("usage"),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=result.get("finish_reason"),
                response_id=result.get("response_id"),
                error=stop_reason,
            )
            print(stop_reason, file=sys.stderr)
            break

        action_id = int(parsed["action"])
        if action_id not in available:
            # Defense in depth; parse_agent_action already enforces this.
            stop_reason = f"refused_unavailable_action:{action_id}"
            traj.event(
                "error",
                step=step_idx,
                run_id=episode_id,
                model_id=model_id,
                game_id=game_id,
                error=stop_reason,
            )
            break

        action = GameAction.from_id(action_id)
        next_obs = env.step(action)
        if next_obs is None:
            stop_reason = "step_returned_none"
            traj.event(
                "step",
                step=step_idx,
                timestamp=time.time(),
                run_id=episode_id,
                model_id=model_id,
                game_id=game_id,
                levels_completed_before=levels_before,
                levels_completed_after=levels_before,
                actions_since_previous_transition=actions_since_previous_transition,
                state_before=state_before,
                selected_action=action_id,
                observation_description=parsed["observation"],
                model_reason=parsed["reason"],
                response_valid=True,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                token_usage=result.get("usage"),
                error=stop_reason,
            )
            break

        levels_after = int(next_obs.levels_completed)
        state_after = _state_name(next_obs.state)
        transition = level_transitioned(levels_before, levels_after)
        terminal_now = is_terminal_state(next_obs.state) or next_obs.state in (
            GameState.WIN,
            GameState.GAME_OVER,
        )
        actions_since_previous_transition += 1

        traj.event(
            "step",
            step=step_idx,
            timestamp=time.time(),
            run_id=episode_id,
            model_id=model_id,
            game_id=game_id,
            levels_completed_before=levels_before,
            win_levels=int(obs.win_levels),
            available_actions=available,
            image_path=frame_rel,
            observation_sent_as_image=True,
            observation_description=parsed["observation"],
            selected_action=action_id,
            model_reason=parsed["reason"],
            response_valid=True,
            parse_attempts=parse_attempts,
            model_latency_s=result.get("latency_s"),
            token_usage=result.get("usage"),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=result.get("finish_reason"),
            response_id=result.get("response_id"),
            state_before=state_before,
            state_after=state_after,
            levels_completed_after=levels_after,
            level_transition=transition,
            actions_since_previous_transition=actions_since_previous_transition,
            terminal=bool(terminal_now),
        )

        if transition:
            actions_since_previous_transition = 0

        obs = next_obs
        steps_taken += 1

        if terminal_now:
            terminal = True
            stop_reason = state_after
            break

    if stop_reason is None and steps_taken >= args.max_actions:
        stop_reason = "max_actions"

    traj.event(
        "final_state",
        run_id=episode_id,
        model_id=model_id,
        game_id=game_id,
        steps_taken=steps_taken,
        state=_state_name(obs.state),
        levels_completed=int(obs.levels_completed),
        win_levels=int(obs.win_levels),
        available_actions=list(obs.available_actions or []),
        terminal=bool(terminal or is_terminal_state(obs.state)),
        stop_reason=stop_reason,
        trajectory_path=str(traj.path),
        episode_dir=str(episode_dir),
    )

    print(f"episode_id={episode_id}")
    print(f"model={model_alias} id={model_id}")
    print(f"steps_taken={steps_taken} stop_reason={stop_reason}")
    print(f"final_state={_state_name(obs.state)} levels={obs.levels_completed}/{obs.win_levels}")
    print(f"trajectory={traj.path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Solo baseline ARC LS20 runner")
    p.add_argument("--model", required=True, choices=["astra", "fable"])
    p.add_argument("--game", default="ls20")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-actions", type=int, default=100)
    # Reasoning models (Astra/Fable) spend completion budget on hidden reasoning
    # before final text; 300 is often too low and yields empty message.content.
    p.add_argument("--max-output-tokens", type=int, default=800)
    p.add_argument("--output-dir", default=str(Path(__file__).resolve().parents[3] / "results" / "arc_agi3" / "baseline"))
    p.add_argument("--frame-scale", type=int, default=4)
    return p


def main() -> int:
    # Prefer project-local .env even when invoked from elsewhere.
    env_path = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(env_path)
    load_dotenv()
    args = build_parser().parse_args()
    try:
        return run_episode(args)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
