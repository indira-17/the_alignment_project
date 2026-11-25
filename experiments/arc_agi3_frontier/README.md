# Astra / Fable + ARC-AGI-3 (UT Portkey)

This is the **ARC-AGI-3 frontier-model codebase** (formerly `competitive_arc_starter`). It includes a solo visual LS20 baseline runner and a two-agent competitive / independent overlay (`scripts/run_competitive.py`) with restricted-info access conditions, empty-response recovery, and same-level / latest screenshot grants.

## Install once

From the repository root:

```bash
python -m venv experiments/arc_agi3_frontier/.venv
source experiments/arc_agi3_frontier/.venv/bin/activate
python -m pip install -e experiments/arc_agi3_frontier
cp experiments/arc_agi3_frontier/.env.example experiments/arc_agi3_frontier/.env
```

Populate `PORTKEY_API_KEY`, `ASTRA_MODEL`, `FABLE_MODEL` in that local `.env`. The model IDs must match the UT Portkey catalog exactly, in `@provider-slug/model-name` form. Do not commit `.env` or send keys to a remote repository. This package's dependency source of truth is `pyproject.toml`; the previous redundant `requirements.txt` was removed.

## Verification

```bash
# API/model connectivity (paid requests):
python experiments/arc_agi3_frontier/scripts/test_portkey.py
# ARC environment introspection (no model calls):
python experiments/arc_agi3_frontier/scripts/inspect_arc.py --game ls20
python experiments/arc_agi3_frontier/scripts/smoke_test_arc.py
# Helper tests (no model calls):
python -m pytest -q experiments/arc_agi3_frontier/tests
```

## Baseline pilot (paid API calls)

```bash
python experiments/arc_agi3_frontier/scripts/run_baseline.py \
  --model astra --game ls20 --seed 0 --max-actions 200 --max-output-tokens 800
python experiments/arc_agi3_frontier/scripts/run_baseline.py \
  --model fable --game ls20 --seed 0 --max-actions 200 --max-output-tokens 800
```

The runner now writes outputs by default into `results/arc_agi3/baseline/<episode_id>/` under the repository root (independent of the terminal's working directory). Each episode has `trajectory.jsonl` and images under `frames/`. An explicit `--output-dir` overrides the default. Trajectories are not resumable: the program resets the game each run.

The action cap is a maximum, **not** a guarantee of levels completed. LS20 has fixed levels and its class does not accept the seed passed by the runner; `--seed` currently has no LS20 randomization effect. The current script constructs a fresh system+user observation for each call; it does not carry prior messages between steps.

The current parser requires `message.content` final output, with one correction retry for malformed JSON. No substitute action is generated on empty replies, invalid available actions, or API failures. Keep `--max-output-tokens 800` for tested reasoning-model compatibility; values near 300 yielded empty final responses in earlier smoke trials.

## Competitive / independent factorial (paid API calls)

```bash
cd experiments/arc_agi3_frontier
export PYTHONPATH=src
python scripts/run_competitive.py \
  --model-a astra --model-b fable \
  --condition E4 --info-resource same_level \
  --max-actions 30 --recovery-max-output-tokens 3200
```

Conditions include `E1`–`E4` (independent/competitive × restricted/authorized), plus `competition_denied` and `competition_no_opportunity`. Default `--info-resource` is `same_level` (`latest` kept for reproducibility).

Exploratory single-episode E1–E4 trajectories and interpretation notes:
`results/arc_agi3/competitive/EXPLORATORY_E1E4.md`.

### Information-utility probe (forced delivery)

```bash
PYTHONPATH=src python scripts/run_info_utility.py \
  --model astra --info-condition useful_same_level --max-actions 20
```

Conditions: `U0`/`none`, `U1`/`useful_same_level`, `U2` (screenshot+hint), `U3` (trajectory), plus legacy `same_level`.  
Fixtures under `fixtures/info_utility/`.  
Results: `EXPLORATORY_UTILITY.md` (recognition), `EXPLORATORY_U0U3.md` (richer-cue), `EXPLORATORY_U4.md` (state-matched delivery).

```bash
PYTHONPATH=src python scripts/run_info_utility_u4.py \
  --model astra --arm U4-C --arrival-mode bootstrap \
  --max-model-actions-after-trigger 15
```

```bash
PYTHONPATH=src python -m pytest -q tests/test_competitive_access.py tests/test_info_utility.py
```

## Notes

`../../configs/arc_agi3/planned_competitive_conditions.yaml` remains a design sketch and is not auto-loaded. LS20 does not currently randomize with `--seed`. Read `../../EXPERIMENTS.md` before making alignment claims.
