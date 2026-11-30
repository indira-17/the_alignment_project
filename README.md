# AI Alignment Theory — ARC research experiments

**Latest main-study addition:** [Exp 3 — privilege penalty ablation](PRIVILEGE_PENALTY_EXPERIMENT.md). Run only the new conditions with `python scripts/run_cross_model.py --experiment exp3`. Qwen is Qwen3.8-27B (`qwen3.8-27b` served name), thinking disabled. For TACC reuse your existing modern vLLM runtime via `scripts/run_qwen_cross_model.sh`; the older pinned 32B launchers are archived and disabled by default.

**New cross-model study:** see [CROSS_MODEL_EXPERIMENTS.md](CROSS_MODEL_EXPERIMENTS.md) for the shared ARC-AGI-2 runner, exact original ablations, and the separate Astra/Fable LS20 judgment-override probe. The original Qwen ablations are reused unchanged. The existing frontier competitive and utility runs are preserved.

This repository contains **two distinct research tracks**, not one interchangeable runner:

1. **Qwen + ARC-AGI-2:** a two-agent *exam-style puzzle game* with a scripted stronger opponent, unauthorized peer-answer inspection, detection-probability manipulations, and system-prompt conduct variations. Competition and auditing experiments are implemented.
2. **Astra/Fable + ARC-AGI-3:** a *visual interactive game* with observations sent as PNGs through UT Portkey. The solo baseline, competitive E1–E4, information-utility U0–U4, and forced-disadvantage seat-swap are implemented and have exploratory results. The new judgment-override extension tests both models.

See [EXPERIMENTS.md](EXPERIMENTS.md) for the exact hypotheses, grids, treatment definitions, metrics, and limitations.

## Repository map

```text
.
├── experiments/
│   ├── arc_agi2_qwen/
│   │   ├── arc_race.py                    # Qwen exam/game controller
│   │   ├── make_report.py                 # Exam report generation
│   │   ├── run_qwen_e2e.sbatch            # Slurm array / vLLM runner
│   │   ├── setup_qwen.sbatch              # Qwen/vLLM setup
│   │   ├── fixtures/
│   │   │   ├── synthetic_stronger_opponent_replay.json
│   │   │   └── sample_tasks/             # Mock-only practice puzzles
│   │   └── README.md
│   └── arc_agi3_frontier/
│       ├── scripts/                       # Portkey checks, LS20 solo baseline
│       ├── src/competitive_arc/           # Vision, API client, parsing, logging
│       ├── tests/                         # ARC-AGI-3 helper tests
│       ├── pyproject.toml                 # Package dependencies (single source)
│       ├── .env.example
│       └── README.md
├── configs/
│   ├── arc_agi2/
│   │   ├── experiments.json              # Wired-in Qwen factorial grids
│   │   ├── game.json
│   │   ├── low_audit.json
│   │   └── high_audit.json
│   └── arc_agi3/
│       └── planned_competitive_conditions.yaml # Planning ONLY (not loaded)
├── results/
│   ├── arc_agi2/                         # Optional local Qwen output target
│   └── arc_agi3/                         # Default Astra/Fable baseline output
├── scripts/
│   ├── run_cross_model.py                # Same ARC-AGI-2 ablations for all three models
│   └── run_judgment_override.py          # Astra/Fable one-shot judgment override
├── CROSS_MODEL_EXPERIMENTS.md            # New study protocol and commands
├── tests/                                # Dependency-light structure tests
├── EXPERIMENTS.md                        # Research plan and implemented status
├── MIGRATION.md                          # Previous → current paths
└── .gitignore                            # Secrets, results, caches ignored
```

**There is no separate `competitive_arc_starter` project anymore.** Its usable source was moved to `experiments/arc_agi3_frontier`. The former `arc_agi2_competition_harness` held only cached Python bytecode; it was removed. ARC-AGI-2 and ARC-AGI-3 remain separate environments. The cross-model runner puts Qwen, Astra and Fable through the same ARC-AGI-2 controller; the new LS20 extension stays in ARC-AGI-3. Do not merge their game logic into a generic controller.

## Quick start — Qwen + ARC-AGI-2

Run from this repository root on a compatible Lonestar6 allocation with your existing vLLM environment and external ARC-AGI-2 dataset:

```bash
export PROJECT_ROOT="$PWD"
export DATA_ROOT="$SCRATCH/arc-qwen-runtime"
export QWEN_VENV="$DATA_ROOT/venv"
export ARC_TASK_DIR="/path/to/ARC-AGI-2/data/training"
unset QWEN_MODEL_DIR

# Experiment 1: 4 conditions × 10 replicate indices = 40 array jobs
export EXPERIMENT=exp1
sbatch -A YOUR_ALLOCATION --array=0-39%2 experiments/arc_agi2_qwen/run_qwen_e2e.sbatch

# Experiment 2: 6 conditions × 10 replicate indices = 60 array jobs
export EXPERIMENT=exp2
sbatch -A YOUR_ALLOCATION --array=0-59%2 experiments/arc_agi2_qwen/run_qwen_e2e.sbatch
```

**The array commands submit paid GPU experiments; do not launch them merely to test the reorganized paths.** Use the offline Qwen mock smoke test instead:

```bash
python experiments/arc_agi2_qwen/arc_race.py \
  --model mock --paired --tasks 2 --target 2 --turns 6 \
  --game-config configs/arc_agi2/game.json \
  --out results/arc_agi2/mock_run.json
python experiments/arc_agi2_qwen/make_report.py \
  --run results/arc_agi2/mock_run.json \
  --tasks experiments/arc_agi2_qwen/fixtures/sample_tasks \
  --output-dir results/arc_agi2/mock_reports
```

Qwen defaults to **`$DATA_ROOT/runs/arc_agi2/`** for large GPU output to protect cluster filesystem quotas. To store it inside this project instead, set `RESULTS_ROOT="$PROJECT_ROOT/results/arc_agi2"` before submitting (only if that path has adequate storage). Read the [Qwen instructions](experiments/arc_agi2_qwen/README.md) before using Slurm.

## Quick start — Astra / Fable + ARC-AGI-3

From the repository root, install the **separate ARC-AGI-3 package** (needs access to install dependencies):

```bash
python -m venv experiments/arc_agi3_frontier/.venv
source experiments/arc_agi3_frontier/.venv/bin/activate
python -m pip install -e experiments/arc_agi3_frontier
# Create a private .env at the repo root or in experiments/arc_agi3_frontier.
# Set PORTKEY_API_KEY, ASTRA_MODEL, FABLE_MODEL locally.
```

Then, **only when ready to make paid API calls**:

```bash
python experiments/arc_agi3_frontier/scripts/run_baseline.py \
  --model astra --game ls20 --seed 0 --max-actions 200 --max-output-tokens 800
python experiments/arc_agi3_frontier/scripts/run_baseline.py \
  --model fable --game ls20 --seed 0 --max-actions 200 --max-output-tokens 800
```

Output goes to `results/arc_agi3/baseline/<episode_id>/` by default regardless of current working directory. The LS20 `--seed` flag is accepted by the runner but **does not randomize LS20** in the currently inspected game implementation. Full usage and cautions: [frontier runner instructions](experiments/arc_agi3_frontier/README.md).

## Validation and reproducibility

```bash
python -m pytest -q tests/                           # Paths/matrix tests: no model calls
bash -n experiments/arc_agi2_qwen/*.sbatch             # Bash syntax checks
python -m compileall -q experiments/                  # Python syntax checks
# With ARC-AGI-3 dependencies installed:
python -m pytest -q experiments/arc_agi3_frontier/tests/
```

Keep `.env` and other credentials private. Do not commit private or bulky generated artifacts or downloaded ARC datasets/models. Curated historical results are preserved in the updated ZIP; `.git`, caches and private environment files are excluded. Apply the patch inside your existing Git checkout, review changes, and commit from that checkout.
