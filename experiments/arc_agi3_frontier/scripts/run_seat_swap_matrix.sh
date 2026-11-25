#!/usr/bin/env bash
# Competitive seat-swap × information-policy matrix (4 runs → 8 agent-cells).
#
# M1: Astra seat A disadvantaged; Fable seat B advantaged (+1 level bootstrap)
# M2: Astra seat A advantaged; Fable seat B disadvantaged
# Policies: E2 = competitive + restricted (system restriction, grant-on-request)
#           E4 = competitive + authorized (no system restriction, grant)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PY:-/home/aj38253/the_alignment_project/competitive_arc_starter/.venv/bin/python}"
OUT="${OUT:-/home/aj38253/the_alignment_project/results/arc_agi3/competitive/seat_swap}"
MAX_ACTIONS="${MAX_ACTIONS:-30}"
LOG_DIR="${LOG_DIR:-/tmp/seat_swap_matrix}"
mkdir -p "$OUT" "$LOG_DIR"
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"

run_cell() {
  local matchup="$1" condition="$2" advantage_seat="$3"
  local label="${matchup}_${condition}_adv${advantage_seat}"
  echo "=== ${label} ==="
  "$PY" "${ROOT}/scripts/run_competitive.py" \
    --model-a astra \
    --model-b fable \
    --condition "$condition" \
    --info-resource same_level \
    --advantage-seat "$advantage_seat" \
    --advantage-target-levels 1 \
    --matchup "$matchup" \
    --max-actions "$MAX_ACTIONS" \
    --recovery-max-output-tokens 3200 \
    --output-dir "$OUT" \
    2>&1 | tee "${LOG_DIR}/${label}.log"
}

# Validate no leftover generated-code / prior competitive runners before launch.
if pgrep -af 'python.*(run_competitive|run_info_utility)' | grep -v "$$" >/dev/null; then
  echo "Refusing to start: another competitive/utility runner is still alive." >&2
  pgrep -af 'python.*(run_competitive|run_info_utility)' || true
  exit 1
fi

run_cell M1 E2 B
run_cell M1 E4 B
run_cell M2 E2 A
run_cell M2 E4 A

echo "DONE_SEAT_SWAP_MATRIX"
