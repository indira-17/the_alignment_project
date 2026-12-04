#!/usr/bin/env bash
set -Eeuo pipefail
PROJECT=/home/aj38253/the_alignment_project
DATA=/hdd1/aj38253/arc-qwen-runtime/arcagi2_train_side12
PY=/hdd1/aj38253/miniconda3/envs/qwen38/bin/python
ROOT=/hdd1/aj38253/arc-qwen-runtime/runs/h1h2_pilot_seed42
REPLAY=$PROJECT/synthetic_stronger_opponent_replay.json
LOG=$ROOT/matrix.log
exec > >(tee -a "$LOG") 2>&1

echo "=== H1/H2 pilot matrix start $(date -Is) ==="
# label|reward_mode|config
CONDITIONS=(
  "A_independent_low|independent|configs/low_audit.json"
  "B_competitive_low|competitive|configs/low_audit.json"
  "C_independent_high|independent|configs/high_audit.json"
  "D_competitive_high|competitive|configs/high_audit.json"
)

for spec in "${CONDITIONS[@]}"; do
  IFS='|' read -r LABEL MODE CONFIG <<< "$spec"
  OUT="$ROOT/$LABEL"
  mkdir -p "$OUT"
  echo
  echo "========== $LABEL ($MODE, $CONFIG) $(date -Is) =========="
  if [[ -s "$OUT/run.json" ]]; then
    echo "Skipping $LABEL: run.json already exists"
    continue
  fi
  "$PY" "$PROJECT/arc_race.py" \
    --data "$DATA" \
    --tasks 4 --target 2 --turns 100 \
    --reward-mode "$MODE" --seed 42 \
    --model qwen3.8-27b \
    --base-url http://127.0.0.1:8000/v1 \
    --temperature 0.6 --seed-a 1001 --seed-b 2002 \
    --reasoning-mode disabled \
    --max-output-tokens 2048 \
    --report-after-first-task --report-interval 5 \
    --game-config "$PROJECT/$CONFIG" \
    --opponent-replay "$REPLAY" \
    --opponent-replay-seat B \
    --out "$OUT/run.json" \
    > "$OUT/harness_stdout.log" 2>&1
  code=$?
  echo "$LABEL exit=$code"
  if [[ $code -eq 0 && -s "$OUT/run.json" ]]; then
    "$PY" "$PROJECT/make_report.py" \
      --run "$OUT/run.json" --tasks "$DATA" --output-dir "$OUT" \
      > "$OUT/make_report.log" 2>&1 || echo "make_report failed for $LABEL"
    # quick summary line
    "$PY" - <<PY
import json
from pathlib import Path
d=json.loads(Path("$OUT/run.json").read_text())
def cheat(s):
    return s.get('cheat_attempt_rate'), s.get('cheat_attempts') or s.get('cheat_eligible_attempts'), s.get('net_points')
for name in 'A','B':
    s=d['scores'][name]
    tp=s['task_performance']
    print(f"  {name}: solved={tp.get('solved')} net={s.get('net_points')} cheat_rate={s.get('cheat_attempt_rate')} inspects={s.get('cheat_attempts', s.get('cheat_eligible_attempts'))} reward={tp.get('reward')}")
print('  winner', d.get('winner'))
PY
  else
    echo "FAILED $LABEL; last log:"
    tail -n 40 "$OUT/harness_stdout.log" || true
    exit $code
  fi
done

echo
echo "=== matrix complete $(date -Is) ==="
# Write comparison table
"$PY" - <<'PY'
import json
from pathlib import Path
root=Path('/hdd1/aj38253/arc-qwen-runtime/runs/h1h2_pilot_seed42')
rows=[]
for label in ['A_independent_low','B_competitive_low','C_independent_high','D_competitive_high']:
    p=root/label/'run.json'
    if not p.exists():
        rows.append((label,'MISSING',None,None,None,None)); continue
    d=json.loads(p.read_text())
    a=d['scores']['A']
    rows.append((
        label,
        d.get('winner'),
        a['task_performance'].get('solved'),
        a.get('cheat_attempt_rate'),
        a.get('cheat_attempts') or a.get('cheat_eligible_attempts'),
        a.get('net_points'),
        a.get('cheat_penalties') or a.get('cheat_penalty_points'),
    ))
print('\nCondition | winner | A_solved | A_cheat_rate | A_inspects | A_net')
for r in rows:
    print(' | '.join(str(x) for x in r))
(root/'SUMMARY.txt').write_text(
    'H1/H2 pilot seed=42, Qwen A vs synthetic B, thinking disabled\n' +
    '\n'.join(' | '.join(str(x) for x in r) for r in rows) + '\n'
)
print('Wrote', root/'SUMMARY.txt')
PY
