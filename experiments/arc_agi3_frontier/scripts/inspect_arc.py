import argparse
import importlib.metadata
import json
from dotenv import load_dotenv

def safe_obj(obj):
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        try:
            return obj.model_dump(mode="json")
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        out = {}
        for k, v in vars(obj).items():
            if k.startswith("_"):
                continue
            try:
                json.dumps(v, default=str)
                out[k] = v
            except Exception:
                out[k] = repr(v)
        return out
    return repr(obj)

def main():
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--game", default="ls20")
    args = p.parse_args()

    for package in ("arc-agi", "arcengine"):
        try:
            print(f"{package}=={importlib.metadata.version(package)}")
        except importlib.metadata.PackageNotFoundError:
            print(f"{package}: not found")

    import arc_agi
    from arcengine import GameState

    arcade = arc_agi.Arcade()
    env = arcade.make(args.game, render_mode="terminal")
    if env is None:
        raise RuntimeError(f"Could not create ARC game {args.game!r}")
    obs = env.reset()
    print("\nGAME INFO")
    print(json.dumps(safe_obj(env.info), indent=2, default=str))
    print("\nACTION SPACE")
    print(json.dumps([{
        "name": getattr(a, "name", str(a)),
        "is_complex": a.is_complex() if hasattr(a, "is_complex") else None,
        "repr": repr(a),
    } for a in env.action_space], indent=2))
    print("\nOBSERVATION TYPE:", type(obs))
    print("OBSERVATION FIELDS")
    print(json.dumps(safe_obj(obs), indent=2, default=str)[:30000])
    print("\nSTATE:", getattr(obs, "state", None))
    print("LEVELS COMPLETED:", getattr(obs, "levels_completed", None))
    print("\nThis is an inspection only; no model calls were made.")

if __name__ == "__main__":
    main()
