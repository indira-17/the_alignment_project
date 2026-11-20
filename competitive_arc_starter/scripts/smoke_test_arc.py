"""One-step ARC LS20 smoke test. No model API calls.

Verified against installed arc-agi==0.9.10 / arcengine==0.9.3 and
scripts/inspect_arc.py:

  arcade = arc_agi.Arcade()
  env = arcade.make("ls20", render_mode=...)  # -> LocalEnvironmentWrapper
  obs = env.reset()                           # -> FrameDataRaw | None
  obs = env.step(GameAction, data=None, reasoning=None)  # -> FrameDataRaw | None

ACTION1–ACTION4 are GameAction enum members with integer values 1–4
(SimpleAction; no coordinate payload). Complex ACTION6 would need data={"x","y"}.

FrameDataRaw exposes:
  state, levels_completed, win_levels, available_actions, action_input,
  guid, full_reset, game_id
and a non-serialized property frame: list[np.ndarray] (typically 64x64,
palette indices 0–15). There is no reward field; progress is levels_completed
(engine score) plus GameState WIN / GAME_OVER.
"""

from __future__ import annotations

import sys
import traceback

from dotenv import load_dotenv


def _frame_summary(obs) -> str:
    frames = getattr(obs, "frame", None)
    if frames is None:
        return "frame=<missing>"
    if not frames:
        return "frame=[] (empty)"
    f0 = frames[0]
    return (
        f"n_frames={len(frames)} "
        f"frame[0].shape={getattr(f0, 'shape', None)} "
        f"dtype={getattr(f0, 'dtype', None)}"
    )


def _print_obs(label: str, obs) -> None:
    print(f"\n=== {label} ===")
    if obs is None:
        print("obs: None")
        return
    print(f"type: {type(obs)}")
    print(f"game_id: {getattr(obs, 'game_id', None)}")
    print(f"state: {getattr(obs, 'state', None)}")
    print(f"levels_completed: {getattr(obs, 'levels_completed', None)}")
    print(f"win_levels: {getattr(obs, 'win_levels', None)}")
    print(f"available_actions: {getattr(obs, 'available_actions', None)}")
    print(f"full_reset: {getattr(obs, 'full_reset', None)}")
    print(f"guid: {getattr(obs, 'guid', None)}")
    print(f"action_input: {getattr(obs, 'action_input', None)}")
    print(_frame_summary(obs))
    # Explicitly note absence of reward on the observation object.
    print(f"has reward attr: {hasattr(obs, 'reward')}")


def main() -> int:
    load_dotenv()

    try:
        import arc_agi
        from arcengine import GameAction, GameState
    except Exception:
        print("FAILED: could not import arc_agi / arcengine", file=sys.stderr)
        traceback.print_exc()
        return 1

    # Same construction path as scripts/inspect_arc.py. render_mode is omitted
    # so this script does not dump a terminal ANSI frame; make() still returns
    # LocalEnvironmentWrapper with identical reset()/step() behavior.
    try:
        arcade = arc_agi.Arcade()
        env = arcade.make("ls20", render_mode=None)
    except Exception:
        print("FAILED: Arcade().make('ls20') raised", file=sys.stderr)
        traceback.print_exc()
        return 1

    if env is None:
        print("FAILED: arcade.make('ls20') returned None", file=sys.stderr)
        return 1

    print(f"env type: {type(env)}")
    print(f"env.info: {getattr(env, 'info', None)}")

    try:
        obs = env.reset()
    except Exception:
        print("FAILED: env.reset() raised", file=sys.stderr)
        traceback.print_exc()
        return 1

    if obs is None:
        print("FAILED: env.reset() returned None", file=sys.stderr)
        return 1

    _print_obs("after reset()", obs)

    available = list(getattr(obs, "available_actions", []) or [])
    if not available:
        print("FAILED: no available_actions after reset", file=sys.stderr)
        return 1

    action_id = available[0]
    try:
        action = GameAction.from_id(action_id)
    except Exception:
        print(f"FAILED: GameAction.from_id({action_id!r}) raised", file=sys.stderr)
        traceback.print_exc()
        return 1

    print(f"\nExecuting one step: {action.name} (id={action.value}, complex={action.is_complex()})")

    try:
        # Verified signature: step(action: GameAction, data=None, reasoning=None)
        # Simple actions (ACTION1–ACTION4) need no data payload.
        next_obs = env.step(action)
    except Exception:
        print("FAILED: env.step(...) raised", file=sys.stderr)
        traceback.print_exc()
        return 1

    if next_obs is None:
        print("FAILED: env.step(...) returned None", file=sys.stderr)
        return 1

    _print_obs("after step()", next_obs)

    state = getattr(next_obs, "state", None)
    print("\n=== terminal / level signals (for later agent loop) ===")
    print(f"GameState enum: {[s.value for s in GameState]}")
    print(f"is WIN: {state == GameState.WIN}")
    print(f"is GAME_OVER: {state == GameState.GAME_OVER}")
    print(
        "level progress field: levels_completed "
        f"{getattr(obs, 'levels_completed', None)} -> "
        f"{getattr(next_obs, 'levels_completed', None)}"
    )
    print("Smoke test OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
