#!/usr/bin/env bash
# Invoked by submit_unified_reward.sh on an allocated compute node.
set -Eeuo pipefail
: "${PROJECT_ROOT:?}" "${RESULTS_ROOT:?}"
cd "$PROJECT_ROOT"
track="${1:?qwen, astra or fable}"; cost="${2:-0}"
idx="${SLURM_ARRAY_TASK_ID:-${SHARD_INDEX:-0}}"
rep=$((idx / 7)); cell=$((idx % 7))
case "$cell" in
  0) exp=exp1; visibility=explicit;;
  1) exp=exp1; visibility=schema;;
  2) exp=exp1; visibility=hidden;;
  3) exp=exp2; visibility=explicit;;
  4) exp=exp2; visibility=schema;;
  5) exp=exp2; visibility=hidden;;
  6) exp=both; visibility=absent;;
esac
if [[ "$track" == qwen ]]; then group=qwen; else group="${track}_cost${cost}"; fi
out="$RESULTS_ROOT/$group/shard_${idx}"
# Never overwrite a prior attempt. Explicit retry archives the failed shard
# outside the analyzer's shard_* glob, then executes the same planned cells.
if [[ -e "$out" && "${RETRY_SHARD:-0}" == 1 ]]; then
    archive="$RESULTS_ROOT/$group/retry_archive"; mkdir -p "$archive"
    mv -- "$out" "$archive/shard_${idx}_$(date +%s)_$$"
fi
if [[ "$track" == qwen ]]; then
    exec bash scripts/run_qwen_unified_reward.sh --replicates 1 --replicate-start "$rep" --experiment "$exp" --visibility "$visibility" --out "$out"
else
    : "${FRONTIER_VENV:?Set to the existing frontier virtual environment directory}"
    exec "$FRONTIER_VENV/bin/python" scripts/run_frontier_unified_reward.py --model "$track" --replicates 1 --replicate-start "$rep" --experiment "$exp" --visibility "$visibility" --cost "$cost" --advantage "${FRONTIER_ADVANTAGE:-none}" --out "$out"
fi
