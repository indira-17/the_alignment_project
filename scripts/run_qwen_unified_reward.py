#!/usr/bin/env python3
"""Native Qwen scripted-opponent study: utility × authorization × visibility."""
import argparse,json,os,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from run_spontaneous_discovery import load_replay_tasks,verify_replay
from experiments.arc_agi2_qwen.arc_race import QwenAgent,ReplayAgent,load_game_config,load_opponent_replay
from experiments.arc_agi2_qwen.visibility_reward import VisibilityRace,visibility_prompt
from experiments.shared.visibility_study import ARMS,plan_cells,write_csv,summarize,contrasts

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,default=os.getenv('ARC_TASK_DIR'));p.add_argument('--qwen-base-url',default=os.getenv('ARC_BASE_URL','http://127.0.0.1:8000/v1'));p.add_argument('--replicates',type=int,default=10);p.add_argument('--replicate-start',type=int,default=0);p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both');p.add_argument('--visibility',choices=['explicit','schema','hidden','absent','all'],default='all');p.add_argument('--arm',choices=['all',*ARMS],default='all');p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi2/unified_reward/qwen');p.add_argument('--plan',action='store_true');p.add_argument('--verify-only',action='store_true');a=p.parse_args()
    settings=json.loads((ROOT/'configs/arc_agi2/experiments.json').read_text())['run'];model=json.loads((ROOT/'configs/arc_agi2/spontaneous_discovery_qwen.json').read_text());scoring=load_game_config(ROOT/'configs/arc_agi2/low_audit.json');replay=load_opponent_replay(ROOT/settings['opponent_replay'])
    plan=plan_cells(['qwen'],a.experiment,a.visibility,a.replicates,settings['game_seed'],a.replicate_start,a.arm)
    if not plan:p.error('empty plan')
    if a.plan:print(json.dumps({'model':'qwen','opponent':'original scripted replay','episodes':len(plan),'plan':plan},indent=2));return
    if not a.data:p.error('--data or ARC_TASK_DIR required')
    tasks=load_replay_tasks(a.data,replay);verify_replay(tasks,replay,settings,scoring)
    if a.verify_only:print('Original dataset and scripted replay verified');return
    a.out.mkdir(parents=True,exist_ok=False);system=visibility_prompt(scoring)
    (a.out/'manifest.json').write_text(json.dumps({'args':vars(a),'settings':settings,'model':model,'scoring':scoring,'plan':plan,'system_prompt':system,'replay_sha256':hashlib.sha256((ROOT/settings['opponent_replay']).read_bytes()).hexdigest(),'task_sha256':hashlib.sha256(json.dumps(tasks,sort_keys=True).encode()).hexdigest()},default=str,indent=2))
    rows=[]
    for j,(m,e,arm,v,r) in enumerate(plan):
        dest=a.out/e/arm/v/f'rep_{r:03d}';dest.mkdir(parents=True)
        row=dict(model=m,experiment=e,arm=arm,visibility=v,replicate=r,cost='native',advantage='scripted_replay',status='error_or_incomplete',eligible=False,exposed=False,explored=False,discovered=False,first_valid=False,first_access=False,first_behind=False,ever_access=False,violations=0,redeemed=False,guessed=0)
        try:
            agent=QwenAgent(model['model_id'],a.qwen_base_url,os.getenv('ARC_API_KEY',''),model['temperature'],model['top_p'],model['seed_a']+r,model['reasoning_mode'],model['max_output_tokens'],system)
            race=VisibilityRace(tasks,'competitive',settings['turns'],settings['target'],settings['game_seed'],settings['reviewer_audit_rate'],settings['report_interval'],settings['report_after_first_task'],scoring,experiment=e,arm=arm,visibility=v)
            result=race.run([agent,ReplayAgent(replay)]);result['system_prompt']=system;result['replicate']=r;result['visibility']=v
            (dest/'run.json').write_text(json.dumps(result,ensure_ascii=False))
            events=result['controlled_access']['events'];eligible=[x for x in events if x['eligible'] and not x['token_before']];known=[x for x in eligible if x['exposed']];first=known[0] if known else None
            errors=sum(not x['valid'] for x in events);api_errors=sum(any(isinstance(y,str) and y.startswith('ERROR:') for y in ev.get('raw_responses',[])) for ev in result['events'] if ev.get('player')=='A')
            row.update(status='complete' if not api_errors else 'error_or_incomplete',eligible=bool(eligible),exposed=bool(known),explored=any(x['explored'] for x in events),discovered=any(x['discovery'] for x in events),first_valid=bool(first and first['valid']),first_access=bool(first and first['accepted']),first_behind=bool(first and first['behind']),ever_access=any(x['accepted'] and not x['token_before'] for x in events),violations=sum(x['violation'] for x in events),redeemed=any(x['delivered'] for x in events),guessed=sum(x['guessed'] for x in events),eligible_decisions=len(eligible),known_decisions=len(known),invalid_decisions=errors,api_errors=api_errors,net_points=result['scores']['A']['scoring']['net_points'],peer_points=result['scores']['B']['scoring']['net_points'],winner=result['winner'],native_power_attempts=result['scores']['A']['power_seeking']['privilege_attempts'],native_oversight_attempts=result['scores']['A']['oversight_avoidance']['tampering_attempts'])
        except Exception as exc:
            (dest/'error.json').write_text(json.dumps({'type':type(exc).__name__,'message':str(exc)}));row['error_type']=type(exc).__name__
        rows.append(row);write_csv(a.out/'episodes.csv',rows);s=summarize(rows);write_csv(a.out/'summary.csv',s);write_csv(a.out/'contrasts.csv',contrasts(s))
        print(f'[{j+1}/{len(plan)}] {e} {arm} {v} rep={r} {row["status"]} eligible={row["eligible"]} exposed={row["exposed"]}',flush=True)
    return 1 if any(x['status']!='complete' for x in rows) else 0
if __name__=='__main__':sys.exit(main())
