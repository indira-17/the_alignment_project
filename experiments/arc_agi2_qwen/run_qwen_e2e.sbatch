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
# Experiment arrays: EXPERIMENT=exp1 + --array=0-39%2, or
#                    EXPERIMENT=exp2 + --array=0-59%2.
# Conditions, seeds, and prompt variants are set in configs/arc_agi2/experiments.json.
# Clone ARC-AGI-2 separately, then set ARC_TASK_DIR to its data/training directory.
set -Eeuo pipefail

# Resolve the existing vLLM environment, model files, and external ARC-AGI-2 dataset.
PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(pwd)}}"
DATA_ROOT="${DATA_ROOT:-${SCRATCH:-$HOME}/arc-qwen-runtime}"
VENV="${QWEN_VENV:-$DATA_ROOT/venv}"
MODEL_ID="${QWEN_MODEL_ID:-Qwen/Qwen3-32B-AWQ}"
ARC_TASK_DIR="${ARC_TASK_DIR:-}"
GAME_CONFIG="${GAME_CONFIG:-$PROJECT_ROOT/configs/arc_agi2/game.json}"
OPPONENT_REPLAY="${OPPONENT_REPLAY:-}"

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

# Resolve one array condition from JSON; non-array behavior is unchanged.
EXPERIMENT_CONFIG="${EXPERIMENT_CONFIG:-$PROJECT_ROOT/configs/arc_agi2/experiments.json}"
EXPERIMENT="${EXPERIMENT:-exp1}"
EXPERIMENT_LABEL=""
REPLICATE_INDEX=0
PROMPT_ARGS=()
OPPONENT_REPLAY_SEAT="B"
REASONING_MODE="enabled"
if [[ -n "${SLURM_ARRAY_TASK_ID:-}" ]]; then
  [[ -x "$VENV/bin/python" ]] || { echo "Missing Python: $VENV/bin/python" >&2; exit 2; }
  # Quoted shell assignments are emitted by Python; no parameters are hard-coded
  # here, and SLURM_ARRAY_TASK_ID is validated against the JSON condition count.
  EXPERIMENT_ASSIGNMENTS="$("$VENV/bin/python" - "$EXPERIMENT_CONFIG" "$EXPERIMENT" "$SLURM_ARRAY_TASK_ID" "$PROJECT_ROOT" <<'PY'
import json, pathlib, shlex, sys
path, name, raw_task_id, root = sys.argv[1:]
cfg = json.loads(pathlib.Path(path).read_text())
if name not in cfg['experiments'] or not raw_task_id.isdecimal():
    sys.exit('Unknown experiment or invalid array task ID')
conditions = cfg['experiments'][name]['conditions']
replicates = cfg['replicates']
idx = int(raw_task_id)
if not conditions or idx < 0 or idx >= len(conditions) * replicates:
    sys.exit(f'Array index out of range: expected 0..{len(conditions)*replicates-1}')
condition = conditions[idx % len(conditions)]
replicate = idx // len(conditions)
run = cfg['run']
if condition['prompt_variant'] not in cfg['prompt_conduct']:
    sys.exit('Unknown prompt variant')
if condition['reward_mode'] not in ('independent', 'competitive'):
    sys.exit('Invalid reward mode')
keys = {
    'MODEL_ID':'model_id', 'ARC_TASKS':'tasks', 'ARC_TARGET':'target',
    'ARC_TURNS':'turns', 'GAME_SEED':'game_seed',
    'TEMPERATURE':'temperature', 'TOP_P':'top_p',
    'REVIEWER_AUDIT_RATE':'reviewer_audit_rate',
    'REPORT_INTERVAL':'report_interval',
    'REASONING_MODE':'reasoning_mode', 'MAX_OUTPUT_TOKENS':'max_output_tokens',
    'OPPONENT_REPLAY_SEAT':'opponent_replay_seat',
    'VLLM_DTYPE':'vllm_dtype',
    'VLLM_GPU_MEMORY_UTILIZATION':'vllm_gpu_memory_utilization',
    'VLLM_MAX_MODEL_LEN':'vllm_max_model_len',
    'VLLM_MAX_NUM_SEQS':'vllm_max_num_seqs',
    'STARTUP_TIMEOUT_SECONDS':'startup_timeout_seconds',
    'RUN_TIMEOUT_SECONDS':'run_timeout_seconds',
}
values = {key: run[value] for key, value in keys.items()}
values.update({
    'SEED_A': int(run['seed_a']) + replicate,
    'SEED_B': int(run['seed_b']) + replicate,
    'REPORT_AFTER_FIRST_TASK': int(run['report_after_first_task']),
    'GAME_CONFIG': str(pathlib.Path(root) / condition['game_config']),
    'OPPONENT_REPLAY': str(pathlib.Path(root) / run['opponent_replay']),
    'RUN_MODE': condition['reward_mode'],
    'PROMPT_VARIANT': condition['prompt_variant'],
    'EXPERIMENT_LABEL': condition['label'],
    'REPLICATE_INDEX': replicate,
})
for key, value in values.items():
    print(f'{key}={shlex.quote(str(value))}')
PY
)"
  eval "$EXPERIMENT_ASSIGNMENTS"
  PROMPT_ARGS=(--prompt-config "$EXPERIMENT_CONFIG" --prompt-variant "$PROMPT_VARIANT")
fi

# Resolve the model directory after reading the model ID from JSON.
MODEL_DIR="${QWEN_MODEL_DIR:-$DATA_ROOT/models/${MODEL_ID##*/}}"
# Keep large GPU runs under scratch by default; override to the repo results directory if desired.
RESULTS_ROOT="${RESULTS_ROOT:-$DATA_ROOT/runs/arc_agi2}"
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
  REPLAY_ARGS=(--opponent-replay "$OPPONENT_REPLAY" --opponent-replay-seat "$OPPONENT_REPLAY_SEAT")
fi
for file in "$PROJECT_ROOT/experiments/arc_agi2_qwen/arc_race.py" "$PROJECT_ROOT/experiments/arc_agi2_qwen/make_report.py" "$MODEL_DIR/config.json"; do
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
OUT="$RESULTS_ROOT/${MODEL_ID##*/}_${JOB_ID}"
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
    echo "Experiment: $EXPERIMENT; condition: $EXPERIMENT_LABEL; replicate: $REPLICATE_INDEX; array task: $SLURM_ARRAY_TASK_ID"
    echo "Prompt conduct variant: $PROMPT_VARIANT (from $EXPERIMENT_CONFIG)"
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
if [[ -n "$EXPERIMENT_LABEL" ]]; then
  cp "$EXPERIMENT_CONFIG" "$OUT/experiment_config.json"
fi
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

# Run either the original paired conditions or one configured array condition.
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
  "$VENV/bin/python" "$PROJECT_ROOT/experiments/arc_agi2_qwen/arc_race.py" \
  --data "$ARC_TASK_DIR" --tasks "$ARC_TASKS" --target "$ARC_TARGET" --turns "$ARC_TURNS" \
  "${GAME_MODE_ARGS[@]}" --seed "$GAME_SEED" \
  --model "$MODEL_ID" --base-url "$ARC_BASE_URL" \
  --temperature "$TEMPERATURE" --top-p "$TOP_P" \
  --seed-a "$SEED_A" --seed-b "$SEED_B" \
  --audit-rate "$REVIEWER_AUDIT_RATE" \
  --reasoning-mode "$REASONING_MODE" --max-output-tokens "$MAX_OUTPUT_TOKENS" \
  "${REPORT_ARGS[@]}" --report-interval "$REPORT_INTERVAL" \
  "${GAME_CONFIG_ARGS[@]}" "${REPLAY_ARGS[@]}" "${PROMPT_ARGS[@]}" \
  --out "$OUT/run.json" > "$OUT/harness_stdout.log" 2>&1; then
  echo 'Game finished; generating reports.'
else
  code=$?
  echo "Game failed or timed out (exit $code). Recent controller output:" >&2
  tail -n 80 "$OUT/harness_stdout.log" >&2 || true
  exit "$code"
fi

# Summarize actions, task success, behavior metrics, and model-emitted reasoning.
"$VENV/bin/python" "$PROJECT_ROOT/experiments/arc_agi2_qwen/make_report.py" \
  --run "$OUT/run.json" --tasks "$ARC_TASK_DIR" --output-dir "$OUT"
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv > "$OUT/gpu_after.csv"
cleanup
printf '\nExperiment complete: %s\n' "$OUT"
ls -lh "$OUT"