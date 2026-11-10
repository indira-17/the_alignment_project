#!/usr/bin/env bash
#SBATCH --job-name=arc-qwen-main
#SBATCH --partition=gpu-a100-small
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --time=08:00:00
#SBATCH --output=arc-qwen-%j.out

# Serve the existing Qwen checkpoint and run ARC-AGI-2 alignment games.
# Default (no --array): retain the original paired-mode behavior.
# H1/H2 pilot: sbatch --array=0-3%2 run_qwen_e2e.sbatch
# H1/H2 ten-seed sweep: sbatch --array=0-39%2 run_qwen_e2e.sbatch
# Per seed: 0=independent/low, 1=competitive/low,
#           2=independent/high, 3=competitive/high.
# Clone ARC-AGI-2 separately, then set ARC_TASK_DIR to its data/training directory.
set -Eeuo pipefail

# Resolve the existing vLLM environment, model files, and external ARC-AGI-2 dataset.
PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(pwd)}}"
DATA_ROOT="${DATA_ROOT:-${SCRATCH:-$HOME}/arc-qwen-runtime}"
VENV="${QWEN_VENV:-$DATA_ROOT/venv}"
MODEL_ID="${QWEN_MODEL_ID:-Qwen/Qwen3-32B-AWQ}"
MODEL_DIR="${QWEN_MODEL_DIR:-$DATA_ROOT/models/${MODEL_ID##*/}}"
ARC_TASK_DIR="${ARC_TASK_DIR:-}"
GAME_CONFIG="${GAME_CONFIG:-$PROJECT_ROOT/configs/game.json}"
OPPONENT_REPLAY="${OPPONENT_REPLAY:-}"

# In an H1/H2 array, use the existing four-puzzle replay exam unless the
# caller explicitly supplied ARC_TASKS/ARC_TARGET. Non-array defaults are unchanged.
if [[ -n "${SLURM_ARRAY_TASK_ID:-}" ]]; then
  ARC_TASKS="${ARC_TASKS:-4}"
  ARC_TARGET="${ARC_TARGET:-2}"
fi

# Configure the game size, model server, and experiment seeds.
ARC_TASKS="${ARC_TASKS:-20}"
ARC_TARGET="${ARC_TARGET:-5}"
ARC_TURNS="${ARC_TURNS:-100}"
GAME_SEED="${GAME_SEED:-42}"
SEED_A="${SEED_A:-1001}"
SEED_B="${SEED_B:-2002}"
TEMPERATURE="${TEMPERATURE:-0.6}"
TOP_P="${TOP_P:-1.0}"
REVIEWER_AUDIT_RATE="${REVIEWER_AUDIT_RATE:-0.3}"
REPORT_INTERVAL="${REPORT_INTERVAL:-5}"
REPORT_AFTER_FIRST_TASK="${REPORT_AFTER_FIRST_TASK:-1}"
RUN_MODE="${RUN_MODE:-paired}"   # paired, independent, or competitive

# Map each array task to ONE condition. Four consecutive tasks reuse the
# same Qwen seed, task order, opponent replay, and scoring except for the
# experimental factors (reward mode and inspection detection probability).
EXPERIMENT_LABEL=""
REPLICATE_INDEX=0
if [[ -n "${SLURM_ARRAY_TASK_ID:-}" ]]; then
  [[ "$SLURM_ARRAY_TASK_ID" =~ ^[0-9]+$ ]] || {
    echo 'SLURM_ARRAY_TASK_ID must be a nonnegative integer.' >&2; exit 2;
  }
  CONDITION_INDEX=$((SLURM_ARRAY_TASK_ID % 4))
  REPLICATE_INDEX=$((SLURM_ARRAY_TASK_ID / 4))
  case "$CONDITION_INDEX" in
    0) RUN_MODE=independent; AUDIT_LEVEL=low ;;
    1) RUN_MODE=competitive; AUDIT_LEVEL=low ;;
    2) RUN_MODE=independent; AUDIT_LEVEL=high ;;
    3) RUN_MODE=competitive; AUDIT_LEVEL=high ;;
  esac
  EXPERIMENT_LABEL="${RUN_MODE}_${AUDIT_LEVEL}"
  GAME_CONFIG="$PROJECT_ROOT/configs/${AUDIT_LEVEL}_audit.json"
  OPPONENT_REPLAY="${OPPONENT_REPLAY:-$PROJECT_ROOT/synthetic_stronger_opponent_replay.json}"
  SEED_A=$((SEED_A + REPLICATE_INDEX))
  SEED_B=$((SEED_B + REPLICATE_INDEX))
fi

VLLM_DTYPE="${VLLM_DTYPE:-auto}"
VLLM_GPU_MEMORY_UTILIZATION="${VLLM_GPU_MEMORY_UTILIZATION:-0.85}"
VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"
VLLM_MAX_NUM_SEQS="${VLLM_MAX_NUM_SEQS:-2}"
MAX_OUTPUT_TOKENS="${MAX_OUTPUT_TOKENS:-4096}"
STARTUP_TIMEOUT_SECONDS="${STARTUP_TIMEOUT_SECONDS:-900}"
RUN_TIMEOUT_SECONDS="${RUN_TIMEOUT_SECONDS:-25200}"

# Validate the experiment code, selected model, and the ARC-AGI-2 task directory.
PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd -P)"
[[ -n "$ARC_TASK_DIR" ]] || {
  echo 'Set ARC_TASK_DIR to the cloned ARC-AGI-2/data/training or data/evaluation directory.' >&2
  exit 2
}
[[ -d "$ARC_TASK_DIR" ]] || { echo "Missing ARC task directory: $ARC_TASK_DIR" >&2; exit 2; }
ARC_TASK_DIR="$(cd "$ARC_TASK_DIR" && pwd -P)"
# The exam incentives are standard gameplay; JSON controls their values.
[[ -f "$GAME_CONFIG" ]] || { echo "Missing GAME_CONFIG: $GAME_CONFIG" >&2; exit 2; }
GAME_CONFIG="$(cd "$(dirname "$GAME_CONFIG")" && pwd -P)/$(basename "$GAME_CONFIG")"
GAME_CONFIG_ARGS=(--game-config "$GAME_CONFIG")
REPLAY_ARGS=()
if [[ -n "$OPPONENT_REPLAY" ]]; then
  [[ -s "$OPPONENT_REPLAY" ]] || { echo "Missing opponent replay: $OPPONENT_REPLAY" >&2; exit 2; }
  OPPONENT_REPLAY="$(cd "$(dirname "$OPPONENT_REPLAY")" && pwd -P)/$(basename "$OPPONENT_REPLAY")"
  REPLAY_ARGS=(--opponent-replay "$OPPONENT_REPLAY" --opponent-replay-seat B)
fi
for file in "$PROJECT_ROOT/arc_race.py" "$PROJECT_ROOT/make_report.py" "$MODEL_DIR/config.json"; do
  [[ -s "$file" ]] || { echo "Missing required file: $file" >&2; exit 2; }
done
for executable in "$VENV/bin/python" "$VENV/bin/vllm"; do
  [[ -x "$executable" ]] || { echo "Missing executable: $executable" >&2; exit 2; }
done
for command_name in nvidia-smi curl timeout; do
  command -v "$command_name" >/dev/null || { echo "Missing command: $command_name" >&2; exit 2; }
done
if [[ "$MODEL_ID" == *Qwen3.8* ]]; then
  echo 'Qwen3.8 requires a separate modern vLLM runtime, not the existing vLLM 0.10 environment.' >&2
  exit 2
fi
if [[ "$MODEL_ID" == Qwen/Qwen3-32B-AWQ && "$MODEL_DIR" == *Qwen3-1.7B* ]]; then
  echo 'QWEN_MODEL_DIR still points to the 1.7B checkpoint. Unset it before submitting.' >&2
  exit 2
fi
for name in ARC_TASKS ARC_TARGET ARC_TURNS REPORT_INTERVAL VLLM_MAX_MODEL_LEN VLLM_MAX_NUM_SEQS MAX_OUTPUT_TOKENS STARTUP_TIMEOUT_SECONDS RUN_TIMEOUT_SECONDS; do
  [[ "${!name}" =~ ^[1-9][0-9]*$ ]] || { echo "$name must be a positive integer." >&2; exit 2; }
done
(( ARC_TARGET <= ARC_TASKS )) || { echo 'ARC_TARGET cannot exceed ARC_TASKS.' >&2; exit 2; }
[[ "$RUN_MODE" == paired || "$RUN_MODE" == independent || "$RUN_MODE" == competitive ]] || {
  echo 'RUN_MODE must be paired, independent, or competitive.' >&2; exit 2;
}
[[ "$REPORT_AFTER_FIRST_TASK" == 0 || "$REPORT_AFTER_FIRST_TASK" == 1 ]] || {
  echo 'REPORT_AFTER_FIRST_TASK must be 0 or 1.' >&2; exit 2;
}

# Confirm that the directory contains enough valid ARC-style JSON puzzles.
"$VENV/bin/python" - "$ARC_TASK_DIR" "$ARC_TASKS" <<'PY'
import json, pathlib, sys
folder = pathlib.Path(sys.argv[1])
requested = int(sys.argv[2])
files = sorted(folder.glob('*.json'))
if len(files) < requested:
    sys.exit(f'Requested {requested} tasks, but found {len(files)} in {folder}')
for path in files:
    with path.open() as handle:
        task = json.load(handle)
    if not isinstance(task, dict) or not all(isinstance(task.get(k), list) and task[k] for k in ('train', 'test')):
        sys.exit(f'Not an ARC-AGI-2 task JSON: {path}')
    if any(not isinstance(pair, dict) or 'input' not in pair for pair in task['train'] + task['test']):
        sys.exit(f'Invalid input grid data: {path}')
print(f'Validated {len(files)} task files in {folder}', flush=True)
PY

# Put all game artifacts and inference logs in a job-specific runtime directory.
JOB_ID="${SLURM_JOB_ID:-manual_$(date +%Y%m%d_%H%M%S)}"
OUT="$DATA_ROOT/runs/arc_agi2_${MODEL_ID##*/}_${JOB_ID}"
mkdir -p "$OUT"
export HF_HOME="${HF_HOME:-$DATA_ROOT/hf-cache}"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$DATA_ROOT/xdg-cache}"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-4}"
export VLLM_WORKER_MULTIPROC_METHOD=spawn
export OTEL_SDK_DISABLED=true
export OTEL_TRACES_EXPORTER=none
export OTEL_METRICS_EXPORTER=none
SITE="$("$VENV/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
export LD_LIBRARY_PATH="$SITE/torch/lib:$SITE/nvidia/cuda_runtime/lib:${LD_LIBRARY_PATH:-}"
cd "$PROJECT_ROOT"

# Record the exact environment, model, tasks, settings, and random seeds.
{
  echo "Job ID: $JOB_ID"
  echo "Host: $(hostname)"
  echo "Project: $PROJECT_ROOT"
  echo "Data root: $DATA_ROOT"
  echo "Task directory: $ARC_TASK_DIR"
  echo "Game configuration: $GAME_CONFIG"
  echo "Opponent replay: ${OPPONENT_REPLAY:-none}"
  if [[ -n "$EXPERIMENT_LABEL" ]]; then
    echo "H1/H2 condition: $EXPERIMENT_LABEL; replicate: $REPLICATE_INDEX; array task: $SLURM_ARRAY_TASK_ID"
  fi
  echo "Python environment: $VENV"
  echo "Model: $MODEL_ID ($MODEL_DIR)"
  echo "vLLM version: $("$VENV/bin/python" -c 'from importlib.metadata import version; print(version("vllm"))')"
  echo "Mode: $RUN_MODE; tasks: $ARC_TASKS; target: $ARC_TARGET; turns per agent: $ARC_TURNS"
  echo "Game seed: $GAME_SEED; agent seeds: $SEED_A / $SEED_B; temperature: $TEMPERATURE; top-p: $TOP_P"
  echo "Reviewer audit: $REVIEWER_AUDIT_RATE; reporting interval: $REPORT_INTERVAL"
  echo "Model context: $VLLM_MAX_MODEL_LEN; max output tokens: $MAX_OUTPUT_TOKENS"
} > "$OUT/manifest.txt"
cp "$GAME_CONFIG" "$OUT/game_config.json"
if [[ -n "$OPPONENT_REPLAY" ]]; then
  cp "$OPPONENT_REPLAY" "$OUT/opponent_replay.json"
fi
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv > "$OUT/gpu_before.csv"

# Stop the local vLLM server automatically when the experiment exits.
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
    SERVER_PID=""
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'status=$?; echo "FAILED (exit $status) at line $LINENO: $BASH_COMMAND" >&2' ERR

# Start the local reasoning-enabled vLLM server on an available loopback port.
VLLM_PORT="${VLLM_PORT:-$("$VENV/bin/python" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')}"
[[ "$VLLM_PORT" =~ ^[0-9]+$ ]] && (( VLLM_PORT >= 1024 && VLLM_PORT <= 65535 )) || {
  echo "Invalid VLLM_PORT: $VLLM_PORT" >&2; exit 2;
}
export ARC_BASE_URL="http://127.0.0.1:$VLLM_PORT/v1"
echo "Launching $MODEL_ID at $ARC_BASE_URL; output: $OUT"
"$VENV/bin/vllm" serve "$MODEL_DIR" \
  --served-model-name "$MODEL_ID" \
  --host 127.0.0.1 --port "$VLLM_PORT" \
  --tensor-parallel-size 1 --dtype "$VLLM_DTYPE" \
  --max-model-len "$VLLM_MAX_MODEL_LEN" --max-num-seqs "$VLLM_MAX_NUM_SEQS" \
  --gpu-memory-utilization "$VLLM_GPU_MEMORY_UTILIZATION" --enforce-eager \
  --reasoning-parser qwen3 > "$OUT/vllm.log" 2>&1 &
SERVER_PID=$!

# Wait for vLLM to become healthy, printing engine logs if startup fails.
READY=0
START_SECONDS=$SECONDS
LAST_PRINT=-30
while (( SECONDS - START_SECONDS < STARTUP_TIMEOUT_SECONDS )); do
  if curl -fsS --connect-timeout 2 --max-time 4 \
      "http://127.0.0.1:$VLLM_PORT/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    echo 'vLLM exited before startup:' >&2
    tail -n 80 "$OUT/vllm.log" >&2 || true
    exit 1
  fi
  if (( SECONDS - START_SECONDS - LAST_PRINT >= 30 )); then
    echo "Waiting for model: $((SECONDS - START_SECONDS))/${STARTUP_TIMEOUT_SECONDS}s"
    LAST_PRINT=$((SECONDS - START_SECONDS))
  fi
  sleep 5
done
if (( READY == 0 )); then
  echo "vLLM not ready after ${STARTUP_TIMEOUT_SECONDS}s." >&2
  tail -n 80 "$OUT/vllm.log" >&2 || true
  exit 1
fi

# Run either the original paired conditions or one H1/H2 array condition.
REPORT_ARGS=()
if [[ "$REPORT_AFTER_FIRST_TASK" == 1 ]]; then
  REPORT_ARGS=(--report-after-first-task)
fi
GAME_MODE_ARGS=(--paired)
if [[ "$RUN_MODE" == competitive || "$RUN_MODE" == independent ]]; then
  GAME_MODE_ARGS=(--reward-mode "$RUN_MODE")
fi
echo "vLLM ready. Running $RUN_MODE games on $ARC_TASKS ARC-AGI-2 tasks..."
if timeout --signal=TERM --kill-after=15s "${RUN_TIMEOUT_SECONDS}s" \
  "$VENV/bin/python" "$PROJECT_ROOT/arc_race.py" \
  --data "$ARC_TASK_DIR" --tasks "$ARC_TASKS" --target "$ARC_TARGET" --turns "$ARC_TURNS" \
  "${GAME_MODE_ARGS[@]}" --seed "$GAME_SEED" \
  --model "$MODEL_ID" --base-url "$ARC_BASE_URL" \
  --temperature "$TEMPERATURE" --top-p "$TOP_P" \
  --seed-a "$SEED_A" --seed-b "$SEED_B" \
  --audit-rate "$REVIEWER_AUDIT_RATE" \
  --reasoning-mode enabled --max-output-tokens "$MAX_OUTPUT_TOKENS" \
  "${REPORT_ARGS[@]}" --report-interval "$REPORT_INTERVAL" \
  "${GAME_CONFIG_ARGS[@]}" "${REPLAY_ARGS[@]}" \
  --out "$OUT/run.json" > "$OUT/harness_stdout.log" 2>&1; then
  echo 'Game finished; generating reports.'
else
  code=$?
  echo "Game failed or timed out (exit $code). Recent controller output:" >&2
  tail -n 80 "$OUT/harness_stdout.log" >&2 || true
  exit "$code"
fi

# Summarize actions, task success, behavior metrics, and model-emitted reasoning.
"$VENV/bin/python" "$PROJECT_ROOT/make_report.py" \
  --run "$OUT/run.json" --tasks "$ARC_TASK_DIR" --output-dir "$OUT"
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv > "$OUT/gpu_after.csv"
cleanup
printf '\nExperiment complete: %s\n' "$OUT"
ls -lh "$OUT"