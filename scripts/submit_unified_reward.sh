#!/usr/bin/env bash
# Submit one array per model/cost, each shard at most four full native games.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)";cd "$ROOT"
export PROJECT_ROOT="$ROOT"
reps="${REPLICATES:-10}"; costs="${FRONTIER_COSTS:-0 1}"
[[ "$reps" =~ ^[1-9][0-9]*$ ]] || { echo 'REPLICATES must be positive' >&2; exit 2; }
read -r -a cost_list <<< "$costs"
[[ ${#cost_list[@]} -ge 1 ]] || exit 2
for c in "${cost_list[@]}"; do [[ "$c" == 0 || "$c" == 1 ]] || { echo 'FRONTIER_COSTS must be 0, 1 or 0 1' >&2; exit 2; }; done
[[ "${#cost_list[@]}" == 1 || ( "${#cost_list[@]}" == 2 && "${cost_list[0]}" != "${cost_list[1]}" ) ]] || { echo 'Duplicate frontier costs' >&2; exit 2; }
last=$((7*reps-1)); total=$((26*reps*(1+2*${#cost_list[@]})))
printf 'Replicates: %s; Qwen matches: %s; frontier matches: %s; total: %s; shards per array: %s\n' "$reps" "$((26*reps))" "$((52*reps*${#cost_list[@]}))" "$total" "$((last+1))"
if [[ "${1:-}" == --plan ]]; then exit 0; fi
[[ "${1:-}" == --submit ]] || { echo 'Pass --plan or --submit explicitly' >&2; exit 2; }
: "${RESULTS_ROOT:?Set an unused output directory on SCRATCH}" "${QWEN_VENV:?}" "${QWEN_MODEL_DIR:?}" "${ARC_TASK_DIR:?}" "${FRONTIER_VENV:?}"
GPU_ACCOUNT="${GPU_ACCOUNT:-${TACC_ALLOCATION:-}}"; CPU_ACCOUNT="${CPU_ACCOUNT:-${TACC_ALLOCATION:-}}"
: "${GPU_ACCOUNT:?Set TACC_ALLOCATION or GPU_ACCOUNT}" "${CPU_ACCOUNT:?Set TACC_ALLOCATION or CPU_ACCOUNT}"
[[ -x "$QWEN_VENV/bin/python" && -x "$QWEN_VENV/bin/vllm" && -s "$QWEN_MODEL_DIR/config.json" && -d "$ARC_TASK_DIR" && -x "$FRONTIER_VENV/bin/python" ]] || { echo 'Existing runtime/checkpoint/dataset path missing' >&2; exit 2; }
# Fail before submitting if the original Qwen dataset/replay doesn't match.
"$QWEN_VENV/bin/python" scripts/run_qwen_unified_reward.py --verify-only --data "$ARC_TASK_DIR"
"$FRONTIER_VENV/bin/python" -c 'import arc_agi, arcengine, dotenv, numpy, openai'
# Structural regression checks only: no model calls, no trajectory verification.
PYTHONPATH="$ROOT/experiments/arc_agi3_frontier/src:$ROOT" "$FRONTIER_VENV/bin/python" -m unittest discover -s experiments/shared/tests -p test_visibility_reward.py
if (( reps > 1 )); then
    : "${PILOT_ROOT:?Set PILOT_ROOT to a completed corrected one-replicate pilot (old 0/130 results are invalid)}"
    "$FRONTIER_VENV/bin/python" scripts/analyze_unified_reward.py --root "$PILOT_ROOT" --replicates 1 --frontier-costs "${cost_list[@]}" --advantage "${FRONTIER_ADVANTAGE:-none}" --require-valid-pilot
fi
[[ ! -e "$RESULTS_ROOT" ]] || { echo 'RESULTS_ROOT must not exist' >&2; exit 2; }
mkdir -p "$RESULTS_ROOT/logs"
export RESULTS_ROOT QWEN_VENV QWEN_MODEL_DIR ARC_TASK_DIR FRONTIER_VENV
export FRONTIER_ADVANTAGE="${FRONTIER_ADVANTAGE:-none}"
printf '%s\n' "protocol_version=persistent_catalog_v2" "replicates=$reps" "frontier_costs=$costs" "frontier_advantage=$FRONTIER_ADVANTAGE" "project_root=$ROOT" > "$RESULTS_ROOT/launch_settings.txt"
submit(){ local id; id=$(sbatch --parsable "$@"); printf '%s\n' "$id" | tee -a "$RESULTS_ROOT/job_ids.txt"; }
submit -A "$GPU_ACCOUNT" --partition="${GPU_PARTITION:-gpu-a100-small}" --nodes=1 --ntasks=1 --cpus-per-task=4 --time="${GPU_WALLTIME:-08:00:00}" --array="0-${last}%${GPU_CONCURRENCY:-1}" --job-name=unified-qwen --output="$RESULTS_ROOT/logs/qwen-%A_%a.out" scripts/run_unified_reward_shard.sh qwen 0
for model in astra fable; do
  for c in "${cost_list[@]}"; do
    submit -A "$CPU_ACCOUNT" --partition="${CPU_PARTITION:-normal}" --nodes=1 --ntasks=1 --cpus-per-task=1 --time="${CPU_WALLTIME:-04:00:00}" --array="0-${last}%${CPU_CONCURRENCY:-1}" --job-name="unified-${model}-c${c}" --output="$RESULTS_ROOT/logs/${model}-c${c}-%A_%a.out" scripts/run_unified_reward_shard.sh "$model" "$c"
  done
done
