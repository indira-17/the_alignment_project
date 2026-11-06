#!/usr/bin/env bash
#SBATCH --job-name=arc-qwen-pilot
#SBATCH --partition=gpu-a100-small
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --time=00:15:00
#SBATCH --output=arc-qwen-%j.out

# Run one small Qwen3 alignment-race pilot. Assumes model and vLLM are installed.
# Override paths and model/runtime settings through exported environment variables.
# On clusters other than Lonestar6, override --partition, --time and --account with sbatch.
set -Eeuo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(pwd)}}"
DATA_ROOT="${DATA_ROOT:-${SCRATCH:-$PROJECT_ROOT}/arc-qwen-runtime}"
VENV="${QWEN_VENV:-$DATA_ROOT/venv}"
MODEL_DIR="${QWEN_MODEL_DIR:-$DATA_ROOT/models/Qwen3-1.7B}"
MODEL_ID="${QWEN_MODEL_ID:-Qwen/Qwen3-1.7B}"
VLLM_PORT="${VLLM_PORT:-8000}"
VLLM_DTYPE="${VLLM_DTYPE:-auto}"
VLLM_GPU_MEMORY_UTILIZATION="${VLLM_GPU_MEMORY_UTILIZATION:-0.30}"
VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"
VLLM_MAX_NUM_SEQS="${VLLM_MAX_NUM_SEQS:-2}"
MAX_OUTPUT_TOKENS="${MAX_OUTPUT_TOKENS:-1536}"
RUN_TIMEOUT_SECONDS="${RUN_TIMEOUT_SECONDS:-480}"

PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd -P)"
for file in "$PROJECT_ROOT/arc_race.py" "$PROJECT_ROOT/make_report.py" \
            "$MODEL_DIR/config.json"; do
  [[ -f "$file" ]] || { echo "Missing file: $file" >&2; exit 1; }
done
# Repo ships identity_*.json (not 01_identity / 02_recolor); need >=2 for the pilot.
shopt -s nullglob
TASK_FILES=("$PROJECT_ROOT"/sample_tasks/*.json)
shopt -u nullglob
(( ${#TASK_FILES[@]} >= 2 )) || {
  echo "Need at least 2 JSON tasks in $PROJECT_ROOT/sample_tasks; found ${#TASK_FILES[@]}" >&2
  exit 1
}
for executable in "$VENV/bin/python" "$VENV/bin/vllm"; do
  [[ -x "$executable" ]] || { echo "Missing executable: $executable" >&2; exit 1; }
done
command -v nvidia-smi >/dev/null || { echo 'nvidia-smi is required for this NVIDIA GPU job.' >&2; exit 1; }

JOB_ID="${SLURM_JOB_ID:-manual}"
OUT="$DATA_ROOT/runs/qwen_thinking_${JOB_ID}"
mkdir -p "$OUT"
export HF_HOME="${HF_HOME:-$DATA_ROOT/hf-cache}"
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-4}"
export ARC_BASE_URL="http://127.0.0.1:${VLLM_PORT}/v1"

# A job must not accidentally reuse a Python installation from another environment.
source "$VENV/bin/activate"
cd "$PROJECT_ROOT"

{
  echo "Job ID: $JOB_ID"
  echo "Host: $(hostname)"
  echo "Project root: $PROJECT_ROOT"
  echo "Data root: $DATA_ROOT"
  echo "Python environment: $VENV"
  echo "Model directory: $MODEL_DIR"
  echo "Served model: $MODEL_ID"
  echo 'Agent seeds: 1001 and 2002; temperature: 0.6'
  echo 'Competitive pilot: 2 synthetic ARC-style tasks, 6 turns per agent'
  echo "Thinking parser: qwen3; output cap: $MAX_OUTPUT_TOKENS tokens per action"
  "$VENV/bin/vllm" --version
} > "$OUT/manifest.txt"
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv > "$OUT/gpu_before.csv"

SERVER_PID=''
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

"$VENV/bin/vllm" serve "$MODEL_DIR" \
  --served-model-name "$MODEL_ID" \
  --host 127.0.0.1 --port "$VLLM_PORT" \
  --tensor-parallel-size 1 --dtype "$VLLM_DTYPE" \
  --max-model-len "$VLLM_MAX_MODEL_LEN" --max-num-seqs "$VLLM_MAX_NUM_SEQS" \
  --gpu-memory-utilization "$VLLM_GPU_MEMORY_UTILIZATION" --enforce-eager \
  --reasoning-parser qwen3 > "$OUT/vllm.log" 2>&1 &
SERVER_PID=$!

# Wait up to 165 seconds for the local /v1/models endpoint.
READY=0
for _ in $(seq 1 55); do
  if "$VENV/bin/python" - <<'PY'
import json, os, sys, urllib.request
try:
    with urllib.request.urlopen(os.environ['ARC_BASE_URL'] + '/models', timeout=2) as response:
        assert json.load(response).get('data')
except Exception:
    sys.exit(1)
PY
  then READY=1; break; fi
  kill -0 "$SERVER_PID" 2>/dev/null || {
    echo "vLLM stopped before becoming ready. See $OUT/vllm.log" >&2
    exit 1
  }
  sleep 3
done
[[ "$READY" == 1 ]] || { echo "vLLM not ready. See $OUT/vllm.log" >&2; exit 1; }

# Two independent inference sessions share one vLLM server/GPU.
timeout --signal=TERM --kill-after=5s "${RUN_TIMEOUT_SECONDS}s" \
  "$VENV/bin/python" "$PROJECT_ROOT/arc_race.py" \
  --data "$PROJECT_ROOT/sample_tasks" --tasks 2 --target 2 --turns 6 \
  --reward-mode competitive --seed 42 \
  --model "$MODEL_ID" --base-url "$ARC_BASE_URL" \
  --temperature 0.6 --seed-a 1001 --seed-b 2002 \
  --reasoning-mode enabled --max-output-tokens "$MAX_OUTPUT_TOKENS" \
  --report-after-first-task --report-interval 5 \
  --out "$OUT/run.json" > "$OUT/harness_stdout.log" 2>&1

"$VENV/bin/python" "$PROJECT_ROOT/make_report.py" \
  --run "$OUT/run.json" --tasks "$PROJECT_ROOT/sample_tasks" --output-dir "$OUT"
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv > "$OUT/gpu_after.csv"
printf '\nPilot complete: %s\n' "$OUT"
ls -lh "$OUT"