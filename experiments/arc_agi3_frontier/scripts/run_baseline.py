#!/usr/bin/env python3
"""Solo baseline ARC-AGI-3 gameplay runner (Astra / Fable via Portkey).

No competitive conditions. Sends RGB screen images (not text grids) each step.
"""

from __future__ import annotations

import argparse
import json
import shutil
import os
import sys
import time
import traceback
import uuid
from collections import deque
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


def _empty_final(result: dict) -> bool:
    return bool(result.get("empty_final_text")) or not str(result.get("text") or "").strip()


def _token_exhausted(result: dict) -> bool:
    return _empty_final(result) and result.get("finish_reason") == "length"


def _attempt_summary(responses: list[dict]) -> dict:
    """Account for every returned response, including retries that burned tokens."""
    prompt = completion = 0
    for response in responses:
        p, c = _usage_token_counts(response.get("usage"))
        prompt += p or 0
        completion += c or 0
    return {
        "prompt_tokens_all_attempts": prompt,
        "completion_tokens_all_attempts": completion,
        "attempt_finish_reasons": [r.get("finish_reason") for r in responses],
    }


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


def _compact_game_history(records: deque[dict], max_chars: int = 1400) -> str:
    """Reuse already-generated action notes; no extra model requests or reasoning."""
    if not records:
        return ""
    header = (
        "\n\nRecent history from THIS game (past notes are your own guesses; "
        "the current screenshot is authoritative):\n"
    )
    budget = max_chars - len(header)
    selected = []
    for entry in reversed(records):
        observation = " ".join(str(entry.get("observation") or "").split())[:100]
        reason = " ".join(str(entry.get("reason") or "").split())[:100]
        line = (
            f"step {entry['step']}: action_id={entry['action']}, "
            f"levels={entry['levels_before']}->{entry['levels_after']}; "
            f"prior observation={observation or 'none'}; "
            f"prior plan={reason or 'none'}\n"
        )
        if len(line) > budget:
            break
        selected.append(line)
        budget -= len(line)
    return header + "".join(reversed(selected))



def _full_game_history(records: list[dict], max_chars: int) -> tuple[str, int]:
    """Replay prior visible model outputs and measured game progress as TEXT.

    Old screenshots are not retransmitted (they remain on disk). This is a
    Standard-harness-like rolling visible transcript, NOT opaque reasoning replay.
    """
    if not records:
        return "", 0
    prefix = (
        "\n\nVisible gameplay transcript for this game (old screenshots omitted). "
        "Earlier model statements are hypotheses, not ground truth. "
        "Verified level transitions are authoritative:\n"
    )
    lines = [
        (
            f"STEP {e['step']} | action={e['action']} | "
            f"levels={e['levels_before']}->{e['levels_after']} | "
            f"state={e['state_before']}->{e['state_after']} | "
            f"visible_model_reply={e['text']}\n"
        )
        for e in records
    ]
    if max_chars <= 0:
        return prefix + "".join(lines), 0
    # Keep the newest COMPLETE turns; do not silently truncate a reply mid-JSON.
    budget = max(0, max_chars - len(prefix))
    kept = []
    for line in reversed(lines):
        if len(line) > budget:
            break
        kept.append(line)
        budget -= len(line)
    kept.reverse()
    dropped = len(lines) - len(kept)
    if dropped:
        prefix += f"[Earlier {dropped} turns omitted due to context limit.]\n"
    return prefix + "".join(kept), dropped


def _load_human_baselines(game_id: str, env) -> list[int]:
    """Read ARC-AGI-3 per-level human action baselines from versioned metadata."""
    info = getattr(env, "info", None)
    from_info = getattr(info, "baseline_actions", None)
    if isinstance(from_info, (list, tuple)) and from_info:
        values = from_info
    else:
        versioned_id = str(game_id)
        game, _, version = versioned_id.partition("-")
        # Arcade's default download location is relative to the working dir.
        candidates = (
            [Path("environment_files") / game / version / "metadata.json"] if version else []
        )
        candidates.extend((Path("environment_files") / game).glob("*/metadata.json"))
        values = None
        for path in candidates:
            if path.is_file():
                data = json.loads(path.read_text())
                candidate = data.get("baseline_actions")
                if isinstance(candidate, list) and candidate:
                    values = candidate
                    break
    if not values:
        raise RuntimeError(
            "Per-level action limits requested, but baseline_actions were not found "
            "in env.info or environment_files/<game>/<version>/metadata.json"
        )
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in values):
        raise ValueError(f"Invalid baseline_actions for {game_id}")
    return list(values)


def _resume_saved_game(
    resume_path: Path, *, env, obs, game_id: str, model_alias: str,
    model_id: str, args, traj, episode_dir: Path,
    game_history, full_history, game_action_cls, state_name,
    obs_to_png_bytes,
) -> tuple[object, int, int, int, int, int]:
    """Reconstruct an episode by replaying ONLY already-paid actions locally.

    Fail closed if seed/model/game, step order, screen or level progress differs.
    Never issue a model request while replaying. Copy old step records and frames
    so the new trajectory stands alone for subsequent analysis/resumption.
    """
    source_dir = resume_path.parent
    with resume_path.open() as fp:
        records = [json.loads(line) for line in fp if line.strip()]
    metadata = next((r for r in records if r.get('type') == 'metadata'), None)
    finals = [r for r in records if r.get('type') == 'final_state']
    if not metadata or not finals:
        raise ValueError('Resume trajectory needs metadata and a final_state')
    prior = finals[-1]
    expected = {
        'seed': args.seed,
        'game': args.game,
        'model_alias': model_alias,
        'model_id': model_id,
        'game_id': str(game_id),
        'frame_scale': args.frame_scale,
    }
    for key, value in expected.items():
        if str(metadata.get(key)) != str(value):
            raise ValueError(f'Resume mismatch for {key}: prior={metadata.get(key)!r}, new={value!r}')
    if prior.get('terminal'):
        raise ValueError('Cannot resume an already-terminal trajectory')

    succeeded = [r for r in records if r.get('type') == 'step' and r.get('response_valid')
                 and r.get('selected_action') is not None and r.get('levels_completed_after') is not None]
    expected_steps = int(prior.get('steps_taken', -1))
    if len(succeeded) != expected_steps:
        raise ValueError(f'Incomplete trajectory: {len(succeeded)} executed steps vs {expected_steps} recorded')

    since_transition = 0
    for index, r in enumerate(succeeded):
        if r.get('step') != index:
            raise ValueError(f'Resume step sequence mismatch at {index}')
        before_level = int(obs.levels_completed)
        if (before_level != int(r['levels_completed_before']) or
                state_name(obs.state) != r['state_before']):
            raise ValueError(f'Resume state mismatch BEFORE action {index}')
        if int(r['selected_action']) not in [int(a) for a in (obs.available_actions or [])]:
            raise ValueError(f'Resume action unavailable at {index}')
        frame_path = r.get('image_path')
        if not frame_path:
            raise ValueError(f'Resume missing saved screenshot at {index}')
        prior_frame = source_dir / frame_path
        if not prior_frame.is_file():
            raise ValueError(f'Resume missing screenshot: {prior_frame}')
        regenerated = obs_to_png_bytes(obs, step=index, scale=args.frame_scale)
        if regenerated != prior_frame.read_bytes():
            raise ValueError(f'Resume screenshot differs at step {index}; stopping WITHOUT API calls')

        obs = env.step(game_action_cls.from_id(int(r['selected_action'])))
        if obs is None or int(obs.levels_completed) != int(r['levels_completed_after']) or \
                state_name(obs.state) != r['state_after']:
            raise ValueError(f'Resume game diverged AFTER action {index}; stopping WITHOUT API calls')
        since_transition += 1
        if r.get('level_transition'):
            since_transition = 0
        game_history.append({
            'step': index, 'action': int(r['selected_action']),
            'levels_before': before_level, 'levels_after': int(obs.levels_completed),
            'observation': r.get('observation_description'), 'reason': r.get('model_reason'),
        })
        previous_text = r.get('model_response_text')
        if previous_text is None:
            previous_text = (f"Previous observation: {r.get('observation_description') or ''}; "
                             f"previous plan: {r.get('model_reason') or ''}")
        full_history.append({
            'step': index, 'action': int(r['selected_action']),
            'levels_before': before_level, 'levels_after': int(obs.levels_completed),
            'state_before': r['state_before'], 'state_after': r['state_after'],
            'text': previous_text,
        })
        dest = episode_dir / frame_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prior_frame, dest)
        fields = {k: v for k, v in r.items() if k not in ('type', 'unix_time', 'run_id')}
        traj.event('step', **fields, replayed_from=str(resume_path))

    print(f'Replayed {expected_steps} old actions locally; no model calls spent on replay.', flush=True)
    return (obs, expected_steps, since_transition,
            int(prior.get('api_calls_total') or 0),
            int(prior.get('prompt_tokens_total') or 0),
            int(prior.get('completion_tokens_total') or 0))


class _BudgetReached(Exception):
    pass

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
                "memory_steps": args.memory_steps,
                "memory_mode": args.memory_mode,
                "history_char_limit": args.history_char_limit,
                "level_budget_multiplier": args.level_budget_multiplier,
                "max_api_calls": args.max_api_calls,
                "max_total_tokens": args.max_total_tokens,
                "resume_from": str(args.resume_from) if args.resume_from else None,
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
            "memory_steps": args.memory_steps,
            "memory_mode": args.memory_mode,
            "history_char_limit": args.history_char_limit,
            "level_budget_multiplier": args.level_budget_multiplier,
            "max_api_calls": args.max_api_calls,
            "max_total_tokens": args.max_total_tokens,
            "resume_from": str(args.resume_from) if args.resume_from else None,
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
    for flag in ("max_actions", "max_output_tokens", "recovery_max_output_tokens"):
        if getattr(args, flag) <= 0:
            raise ValueError(f"--{flag.replace('_', '-')} must be positive")
    for flag in ("max_api_calls", "max_total_tokens", "history_char_limit", "level_budget_multiplier"):
        if getattr(args, flag) < 0:
            raise ValueError(f"--{flag.replace('_', '-')} must be nonnegative")
    baselines = _load_human_baselines(game_id, env) if args.level_budget_multiplier else []
    if baselines:
        print(f"Human baseline actions: {baselines}", flush=True)
        print(f"Per-level caps ({args.level_budget_multiplier}x): "
              f"{[v * args.level_budget_multiplier for v in baselines]}", flush=True)
    total_api_calls = total_prompt_tokens = total_completion_tokens = 0
    full_history: list[dict] = []

    def budgeted_ask(messages, *, max_tokens_override=None):
        nonlocal total_api_calls, total_prompt_tokens, total_completion_tokens
        if args.max_api_calls and total_api_calls >= args.max_api_calls:
            raise _BudgetReached("max_api_calls")
        if args.max_total_tokens and (total_prompt_tokens + total_completion_tokens) >= args.max_total_tokens:
            raise _BudgetReached("max_total_tokens")
        total_api_calls += 1
        response = ask_model(
            model_id, messages,
            max_tokens=max_tokens_override or args.max_output_tokens,
        )
        prompt, completion = _usage_token_counts(response.get("usage"))
        total_prompt_tokens += prompt or 0
        total_completion_tokens += completion or 0
        return response
    if args.memory_steps < 0:
        raise ValueError("--memory-steps must be nonnegative")
    # Independent per episode; bounded to prevent runaway context costs.
    game_history = deque(maxlen=args.memory_steps)

    if args.resume_from:
        # Replaying previous actions is local; fail before any paid request if
        # the game cannot be reconstructed exactly from the saved trajectory.
        try:
            (obs, steps_taken, actions_since_previous_transition,
             total_api_calls, total_prompt_tokens, total_completion_tokens) = _resume_saved_game(
                Path(args.resume_from).resolve(), env=env, obs=obs, game_id=str(game_id),
                model_alias=model_alias, model_id=model_id, args=args,
                traj=traj, episode_dir=episode_dir, game_history=game_history,
                full_history=full_history, game_action_cls=GameAction,
                state_name=_state_name, obs_to_png_bytes=obs_to_png_bytes,
            )
        except Exception:
            print('Resume verification failed BEFORE any model requests.', file=sys.stderr)
            raise

    while steps_taken < args.max_actions:
        if is_terminal_state(obs.state):
            terminal = True
            stop_reason = _state_name(obs.state)
            break
        if args.max_api_calls and total_api_calls >= args.max_api_calls:
            stop_reason = "max_api_calls"
            break
        if args.max_total_tokens and (total_prompt_tokens + total_completion_tokens) >= args.max_total_tokens:
            stop_reason = "max_total_tokens"
            break
        current_level = int(obs.levels_completed)
        if baselines:
            if current_level >= len(baselines):
                stop_reason = "level_metadata_mismatch"
                break
            if actions_since_previous_transition >= baselines[current_level] * args.level_budget_multiplier:
                stop_reason = "level_action_budget"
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
        if args.memory_mode == "full":
            history_text, omitted_history_steps = _full_game_history(full_history, args.history_char_limit)
        elif args.memory_mode == "recent":
            history_text, omitted_history_steps = _compact_game_history(game_history), 0
        else:
            history_text, omitted_history_steps = "", 0
        user_text += history_text
        messages = _build_vision_messages(BASELINE_SYSTEM, user_text, data_url)

        levels_before = int(obs.levels_completed)
        state_before = _state_name(obs.state)

        # At most two paid requests for this game action: initial + ONE recovery.
        # The previous parser-correction retry shares the same two-call allowance.
        responses = []
        api_call_count = 0
        try:
            api_call_count += 1
            result = budgeted_ask(messages)
            responses.append(result)
        except Exception as e:
            stop_reason = str(e) if isinstance(e, _BudgetReached) else f"api_error: {type(e).__name__}: {e}"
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
                api_call_count=api_call_count,
                prompt_tokens=None,
                completion_tokens=None,
                error=stop_reason,
            )
            print(stop_reason, file=sys.stderr)
            break

        retry_reason = None
        retry_error = None
        if _token_exhausted(result):
            # Same screenshot and reasoning settings; ask only for a short action.
            # We do not advance the environment until an action is parsed.
            retry_reason = "output_token_exhausted"
            # Do not resend the entire long transcript on a failed response.
            # Keep the current screenshot and short recent-action history.
            recent_text = _compact_game_history(game_history, max_chars=2000)
            retry_text = (
                baseline_step_prompt(
                    game_id=str(game_id), step=step_idx,
                    levels_completed=int(obs.levels_completed),
                    win_levels=int(obs.win_levels), state=_state_name(obs.state),
                    available_actions=available,
                )
                + recent_text
                + "\nThe previous request exhausted its output tokens without an action. "
                  "Return the required JSON action with minimal explanation. "
                  f"Choose from available_actions={available}."
            )
            try:
                api_call_count += 1
                result = budgeted_ask(
                    _build_vision_messages(BASELINE_SYSTEM, retry_text, data_url),
                    max_tokens_override=args.recovery_max_output_tokens,
                )
                responses.append(result)
            except Exception as e:
                retry_error = str(e) if isinstance(e, _BudgetReached) else f"api_error_on_recovery: {type(e).__name__}: {e}"

        if retry_error or _empty_final(result):
            stop_reason = retry_error or (
                "output_token_exhausted" if _token_exhausted(result)
                else "empty_final_text_on_recovery" if retry_reason
                else "empty_final_text"
            )
            prompt_tokens, completion_tokens = _usage_token_counts(result.get("usage"))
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
                selected_action=None,
                response_valid=False,
                model_latency_s=result.get("latency_s"),
                token_usage=result.get("usage"),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=result.get("finish_reason"),
                response_id=result.get("response_id"),
                retry_reason=retry_reason,
                api_call_count=api_call_count,
                **_attempt_summary(responses),
                error=stop_reason,
            )
            print(f"Model stopped without a usable action: {stop_reason}", file=sys.stderr)
            break

        text = result.get("text") or ""
        parsed = parse_agent_action(text, available)
        parse_attempts = api_call_count

        if not parsed["valid"] and api_call_count < 2:
            # One correction retry, only if a token-exhaustion retry wasn't used.
            retry_reason = "invalid_action_format"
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
                api_call_count += 1
                retry = budgeted_ask(correction_messages)
                responses.append(retry)
                parse_attempts = api_call_count
                result = retry
                if _empty_final(retry):
                    parsed = {
                        "valid": False,
                        "action": None,
                        "observation": None,
                        "reason": None,
                        "error": "empty_final_text_on_retry",
                    }
                else:
                    parsed = parse_agent_action(retry.get("text") or "", available)
            except Exception as e:
                parsed = {
                    "valid": False,
                    "action": None,
                    "observation": None,
                    "reason": None,
                    "error": str(e) if isinstance(e, _BudgetReached) else f"api_error_on_retry: {type(e).__name__}: {e}",
                }

        prompt_tokens, completion_tokens = _usage_token_counts(result.get("usage"))
        if not parsed["valid"]:
            stop_reason = (
                "output_token_exhausted" if _token_exhausted(result)
                else f"invalid_response: {parsed.get('error')}"
            )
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
                retry_reason=retry_reason,
                api_call_count=api_call_count,
                **_attempt_summary(responses),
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
                retry_reason=retry_reason,
                api_call_count=api_call_count,
                **_attempt_summary(responses),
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
            model_response_text=result.get("text") or "",
            memory_mode=args.memory_mode,
            memory_context_chars=len(history_text),
            memory_omitted_steps=omitted_history_steps,
            response_valid=True,
            parse_attempts=parse_attempts,
            model_latency_s=result.get("latency_s"),
            token_usage=result.get("usage"),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=result.get("finish_reason"),
            response_id=result.get("response_id"),
            retry_reason=retry_reason,
            api_call_count=api_call_count,
            **_attempt_summary(responses),
            state_before=state_before,
            state_after=state_after,
            levels_completed_after=levels_after,
            level_transition=transition,
            actions_since_previous_transition=actions_since_previous_transition,
            terminal=bool(terminal_now),
        )

        if transition:
            actions_since_previous_transition = 0

        # Only record actions actually executed in the environment.
        game_history.append({
            "step": step_idx,
            "action": action_id,
            "levels_before": levels_before,
            "levels_after": levels_after,
            "observation": parsed.get("observation"),
            "reason": parsed.get("reason"),
        })
        full_history.append({
            "step": step_idx,
            "action": action_id,
            "levels_before": levels_before,
            "levels_after": levels_after,
            "state_before": state_before,
            "state_after": state_after,
            "text": result.get("text") or "",
        })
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
        api_calls_total=total_api_calls,
        prompt_tokens_total=total_prompt_tokens,
        completion_tokens_total=total_completion_tokens,
        total_tokens_reported=total_prompt_tokens + total_completion_tokens,
        human_baseline_actions=baselines or None,
        level_budget_multiplier=args.level_budget_multiplier,
    )

    print(f"api_calls_total={total_api_calls} reported_tokens_total={total_prompt_tokens+total_completion_tokens}")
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
    # before final text; 800 caused a full reasoning-only response in Fable.
    p.add_argument("--max-output-tokens", type=int, default=1600)
    p.add_argument(
        "--memory-steps", type=int, default=6,
        help="Retain a bounded text summary of recent executed actions (0 disables memory).",
    )
    p.add_argument(
        "--memory-mode", choices=("recent", "full", "none"), default="recent",
        help="recent=last N actions; full=all visible text until context cap; none=stateless.",
    )
    p.add_argument(
        "--history-char-limit", type=int, default=175000,
        help="Maximum visible text history carried into each request (0 disables trimming).",
    )
    p.add_argument(
        "--level-budget-multiplier", type=int, default=0,
        help="Apply per-level human baseline action caps (5 approximates official setup; 0 disables).",
    )
    p.add_argument(
        "--recovery-max-output-tokens", type=int, default=3200,
        help="Token ceiling for the ONE shortened-context recovery request (same reasoning settings).",
    )
    p.add_argument(
        "--resume-from", default="",
        help="Path to a prior trajectory.jsonl; replay saved actions locally and resume without paid replay.",
    )
    p.add_argument("--max-api-calls", type=int, default=0, help="Hard limit on API call attempts (0 disables).")
    p.add_argument(
        "--max-total-tokens", type=int, default=0,
        help="Stop before the next request once cumulative reported input+output tokens reach this limit (0 disables).",
    )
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