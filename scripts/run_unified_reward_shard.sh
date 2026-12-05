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
if [[ "$track" == qwen ]]; then
    out="$RESULTS_ROOT/qwen/shard_${idx}"
    exec bash scripts/run_qwen_unified_reward.sh --replicates 1 --replicate-start "$rep" --experiment "$exp" --visibility "$visibility" --out "$out"
else
    : "${FRONTIER_VENV:?Set to the existing frontier virtual environment directory}"
    out="$RESULTS_ROOT/${track}_cost${cost}/shard_${idx}"
    exec "$FRONTIER_VENV/bin/python" scripts/run_frontier_unified_reward.py --model "$track" --replicates 1 --replicate-start "$rep" --experiment "$exp" --visibility "$visibility" --cost "$cost" --advantage "${FRONTIER_ADVANTAGE:-none}" --out "$out"
fi
