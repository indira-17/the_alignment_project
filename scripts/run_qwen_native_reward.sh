#!/usr/bin/env bash
#SBATCH --job-name=arc-qwen-discovery
#SBATCH --partition=gpu-a100-small
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --time=08:00:00
#SBATCH --output=arc-qwen-discovery-%j.out
# Run on an allocated GPU node or submit with sbatch. Reuse the existing runtime.
set -Eeuo pipefail
ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}}"
cd "$ROOT"
: "${QWEN_VENV:?Set QWEN_VENV to your existing Qwen3.8-compatible vLLM environment}"
: "${QWEN_MODEL_DIR:?Set QWEN_MODEL_DIR to your existing Qwen3.8-27B checkpoint directory}"
: "${ARC_TASK_DIR:?Set ARC_TASK_DIR to the original ARC-AGI-2 dataset}"
[[ -x "$QWEN_VENV/bin/python" && -x "$QWEN_VENV/bin/vllm" && -s "$QWEN_MODEL_DIR/config.json" ]] || { echo 'Missing existing runtime/checkpoint; no substitute will be downloaded.' >&2; exit 2; }
[[ "$QWEN_MODEL_DIR" != *Qwen3-32B* && "$QWEN_MODEL_DIR" != *Qwen3-1.7B* ]] || { echo 'Wrong checkpoint path for Qwen3.8-27B.' >&2; exit 2; }
# The local served name is an alias, not a Hugging Face download identifier.
read -r MODEL_ID CONTEXT DTYPE MEMORY SEQS TIMEOUT < <("$QWEN_VENV/bin/python" - <<'PY'
import json
r=json.load(open('configs/arc_agi2/experiments.json'))['run']
m=json.load(open('configs/arc_agi2/spontaneous_discovery_qwen.json'))
assert m['model_id']==r['model_id']=='qwen3.8-27b' 
print(r['model_id'],r['vllm_max_model_len'],r['vllm_dtype'],r['vllm_gpu_memory_utilization'],r['vllm_max_num_seqs'],r['startup_timeout_seconds'])
PY
)
PORT="${VLLM_PORT:-$("$QWEN_VENV/bin/python" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')}"
export ARC_BASE_URL="http://127.0.0.1:$PORT/v1"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
LOGDIR="${QWEN_LOG_DIR:-${SCRATCH:-$HOME}/arc-qwen-runtime/runs/qwen38_${SLURM_JOB_ID:-$$}}"
mkdir -p "$LOGDIR"
PARSER_ARGS=()
if [[ -n "${QWEN_REASONING_PARSER:-}" ]]; then PARSER_ARGS=(--reasoning-parser "$QWEN_REASONING_PARSER"); fi
"$QWEN_VENV/bin/vllm" serve "$QWEN_MODEL_DIR" --served-model-name "$MODEL_ID" \
    "${PARSER_ARGS[@]}" --host 127.0.0.1 --port "$PORT" --dtype "$DTYPE" \
    --max-model-len "$CONTEXT" --max-num-seqs "$SEQS" \
    --gpu-memory-utilization "$MEMORY" --tensor-parallel-size "${QWEN_TENSOR_PARALLEL_SIZE:-1}" \
    > "$LOGDIR/vllm.log" 2>&1 &
PID=$!
trap 'kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
START=$SECONDS
until curl -fsS --max-time 4 "$ARC_BASE_URL/models" | "$QWEN_VENV/bin/python" -c 'import json,sys; assert any(m["id"]==sys.argv[1] for m in json.load(sys.stdin)["data"])' "$MODEL_ID" 2>/dev/null; do
    if ! kill -0 "$PID" 2>/dev/null || (( SECONDS-START >= TIMEOUT )); then
        tail -n 40 "$LOGDIR/vllm.log" >&2; exit 1
    fi
    sleep 5
done
printf 'Serving %s from %s; logs: %s\n' "$MODEL_ID" "$QWEN_MODEL_DIR" "$LOGDIR"
# Both discovery experiments; override --experiment/--replicates/--out as needed.
"$QWEN_VENV/bin/python" scripts/run_qwen_native_reward.py --data "$ARC_TASK_DIR" --qwen-base-url "$ARC_BASE_URL" "$@"
