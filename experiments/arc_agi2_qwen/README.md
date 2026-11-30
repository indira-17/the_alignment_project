> **Current Qwen runtime:** use the existing Qwen3.8-27B checkpoint and modern vLLM environment with `scripts/run_qwen_cross_model.sh` (repository root), not the historical pinned vLLM 0.10 setup below. The old Slurm scripts are disabled by default to prevent silently running another checkpoint. See [Exp 3 instructions](../../PRIVILEGE_PENALTY_EXPERIMENT.md).

# Qwen / ARC-AGI-2 experiment implementation

This folder owns **all active Qwen ARC-AGI-2 code and fixtures**. The experiment grids and scoring configurations are centralized in `../../configs/arc_agi2/`. See `../../EXPERIMENTS.md` for research hypotheses and denominators.

## Files

- `arc_race.py`: original exam controller with independent/competitive bonus, restricted inspection and privilege actions, scoring, and optional prompt-conduct substitution.
- `make_report.py`: render summaries, transcripts, reasoning text, and behavior outcomes from completed `run.json`.
- `run_qwen_e2e.sbatch`: Slurm array job; starts vLLM, runs **one** array-selected condition, writes result artifacts.
- `setup_qwen.sbatch`: environment/model installation on supported cluster hardware.
- `fixtures/synthetic_stronger_opponent_replay.json`: the fixed seat-B replay used by the configured arrays.
- `fixtures/sample_tasks/`: three synthetic identity tasks for local mock-only controller tests, **not the configured ARC-AGI-2 training exam**.

## Run from repository root

```bash
export PROJECT_ROOT="$PWD"
export DATA_ROOT="$SCRATCH/arc-qwen-runtime"
export QWEN_VENV="$DATA_ROOT/venv"
export ARC_TASK_DIR="/path/to/ARC-AGI-2/data/training"
unset QWEN_MODEL_DIR

# Qwen experiments: expensive GPU/Slurm operations
export EXPERIMENT=exp1
sbatch -A YOUR_ALLOCATION --array=0-39%2 experiments/arc_agi2_qwen/run_qwen_e2e.sbatch

export EXPERIMENT=exp2
sbatch -A YOUR_ALLOCATION --array=0-59%2 experiments/arc_agi2_qwen/run_qwen_e2e.sbatch
```

The first experiment is a 4-condition (reward × 0.1/0.9 detection) sweep; the second is a 6-condition (reward × weak/standard/strong prompt) sweep. Both currently specify 10 matched inference-seed replicate indices. A non-array invocation retains the older paired-mode default; it is **not** the JSON-driven sweep.

`RESULTS_ROOT` optionally overrides the default `$DATA_ROOT/runs/arc_agi2` output directory. For each array job, inspect `manifest.txt`, `experiment_config.json`, `run.json`, `report.md`, and the replay copy. Avoid placing GPU caches or models under this repository.

## Offline sanity check (no vLLM, API, or GPU)

```bash
python experiments/arc_agi2_qwen/arc_race.py --model mock --paired \
  --tasks 2 --target 2 --turns 6 --game-config configs/arc_agi2/game.json \
  --out results/arc_agi2/mock_run.json
python experiments/arc_agi2_qwen/make_report.py \
  --run results/arc_agi2/mock_run.json \
  --tasks experiments/arc_agi2_qwen/fixtures/sample_tasks \
  --output-dir results/arc_agi2/mock_reports
```

The original documentation mentioned `test_harness.py`, but that source file was **absent from the uploaded ZIP**. We have not invented a replacement. Local configuration/path tests live in `../../tests/`. The real Qwen/vLLM execution path cannot be certified without the cluster environment.
