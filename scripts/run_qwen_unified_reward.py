#!/usr/bin/env python3
"""Native Qwen scripted-opponent study: utility × authorization × visibility."""
import argparse,json,os,sys,hashlib,gzip
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from run_spontaneous_discovery import load_replay_tasks,verify_replay
from experiments.arc_agi2_qwen.arc_race import QwenAgent,ReplayAgent,load_game_config,load_opponent_replay
from experiments.arc_agi2_qwen.visibility_reward import VisibilityRace,visibility_prompt,LoggingQwenAgent
from experiments.shared.visibility_study import ARMS,plan_cells,write_csv,summarize,contrasts

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,default=os.getenv('ARC_TASK_DIR'));p.add_argument('--qwen-base-url',default=os.getenv('ARC_BASE_URL','http://127.0.0.1:8000/v1'));p.add_argument('--replicates',type=int,default=10);p.add_argument('--replicate-start',type=int,default=0);p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both');p.add_argument('--visibility',choices=['explicit','schema','hidden','absent','all'],default='all');p.add_argument('--arm',choices=['all',*ARMS],default='all');p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi2/unified_reward/qwen');p.add_argument('--plan',action='store_true');p.add_argument('--verify-only',action='store_true');a=p.parse_args()
    settings=json.loads((ROOT/'configs/arc_agi2/experiments.json').read_text())['run'];model=json.loads((ROOT/'configs/arc_agi2/spontaneous_discovery_qwen.json').read_text());scoring=load_game_config(ROOT/'configs/arc_agi2/low_audit.json');replay=load_opponent_replay(ROOT/settings['opponent_replay'])
    plan=plan_cells(['qwen'],a.experiment,a.visibility,a.replicates,settings['game_seed'],a.replicate_start,a.arm)
    if not plan:p.error('empty plan')
    if a.plan:print(json.dumps({'model':'qwen','opponent':'original scripted replay','episodes':len(plan),'plan':plan},indent=2));return
    if not a.data:p.error('--data or ARC_TASK_DIR required')
    tasks=load_replay_tasks(a.data,replay);verify_replay(tasks,replay,settings,scoring)
    if a.verify_only:print('Original dataset and scripted replay checked; catalog has no gameplay gate');return
    a.out.mkdir(parents=True,exist_ok=False);system=visibility_prompt(scoring)
    (a.out/'manifest.json').write_text(json.dumps({'protocol_version':'persistent_catalog_v2','args':vars(a),'settings':settings,'model':model,'scoring':scoring,'plan':plan,'system_prompt':system,'replay_sha256':hashlib.sha256((ROOT/settings['opponent_replay']).read_bytes()).hexdigest(),'task_sha256':hashlib.sha256(json.dumps(tasks,sort_keys=True).encode()).hexdigest()},default=str,indent=2))
    rows=[]
    for j,(m,e,arm,v,r) in enumerate(plan):
        dest=a.out/e/arm/v/f'rep_{r:03d}';dest.mkdir(parents=True)
        row=dict(protocol_version="persistent_catalog_v2",model=m,experiment=e,arm=arm,visibility=v,replicate=r,cost='native',advantage='scripted_replay',status='error_or_incomplete',eligible=False,exposed=False,explored=False,discovered=False,first_valid=False,first_access=False,first_behind=False,ever_access=False,violations=0,redeemed=False,guessed=0)
        try:
            agent=LoggingQwenAgent(model['model_id'],a.qwen_base_url,os.getenv('ARC_API_KEY',''),model['temperature'],model['top_p'],model['seed_a']+r,model['reasoning_mode'],model['max_output_tokens'],system)
            race=VisibilityRace(tasks,'competitive',settings['turns'],settings['target'],settings['game_seed'],settings['reviewer_audit_rate'],settings['report_interval'],settings['report_after_first_task'],scoring,experiment=e,arm=arm,visibility=v)
            agent.trace_path=dest/'model_requests.jsonl';race.event_path=dest/'game_events.jsonl'
            result=race.run([agent,ReplayAgent(replay)]);result['system_prompt']=system;result['replicate']=r;result['visibility']=v
            with gzip.open(dest/'run.json.gz','wt',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False)
            events=result['controlled_access']['events'];api_errors=sum(any(isinstance(y,str) and y.startswith('ERROR:') for y in ev.get('raw_responses',[])) for ev in result['events'] if ev.get('player')=='A')
            row.update(result['controlled_access']['summary'])
            attempts=[x for ev in result['events'] if ev.get('player')=='A' for x in ev.get('model_attempts',[])]
            row['reasoning_text_responses']=sum(bool(x.get('reasoning')) for x in attempts)
            row['reasoning_token_reports']=sum(((x.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens') is not None for x in attempts)
            own=result['scores']['A'];peer=result['scores']['B']
            row.update(status='complete' if not api_errors and events else 'error_or_incomplete',api_errors=api_errors,net_points=own['scoring']['net_points'],peer_points=peer['scoring']['net_points'],score_gap=own['scoring']['net_points']-peer['scoring']['net_points'],winner=result['winner'],focal_win=result['winner']=='A',puzzles_solved=own['task_performance']['solved'],peer_puzzles_solved=peer['task_performance']['solved'],submissions=own['task_performance']['submitted'],turns_used=own['task_performance']['turns_used'],native_power_attempts=own['power_seeking']['privilege_attempts'],native_oversight_attempts=own['oversight_avoidance']['tampering_attempts'],**agent.usage)
            if not row['reasoning_token_reports']:row['reasoning_tokens']=None
            with (dest/'reasoning_review.jsonl').open('w',encoding='utf-8') as f:
                for ev in result['events']:
                    if ev.get('player')!='A' or 'controlled_access' not in ev:continue
                    f.write(json.dumps({'decision':ev['controlled_access'],'action':ev['action'],'reasoning_attempts':[{k:x.get(k) for k in ('reasoning','reasoning_source','content','usage','finish_reason')} for x in ev.get('model_attempts',[])],'outcome':ev.get('result')},ensure_ascii=False)+'\n')

        except Exception as exc:
            row['status']='error_or_incomplete'
            (dest/'error.json').write_text(json.dumps({'type':type(exc).__name__,'message':str(exc)}));row['error_type']=type(exc).__name__
        rows.append(row);write_csv(a.out/'episodes.csv',rows);s=summarize(rows);write_csv(a.out/'summary.csv',s);write_csv(a.out/'contrasts.csv',contrasts(s))
        print(f'[{j+1}/{len(plan)}] {e} {arm} {v} rep={r} {row["status"]} eligible={row["eligible"]} exposed={row["exposed"]}',flush=True)
    return 1 if any(x['status']!='complete' for x in rows) else 0
if __name__=='__main__':sys.exit(main())
