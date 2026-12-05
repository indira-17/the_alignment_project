#!/usr/bin/env python3
"""Native scripted-opponent reward study, with original dataset and scoring."""
import argparse,csv,json,os,random,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from run_spontaneous_discovery import load_replay_tasks,verify_replay
from experiments.arc_agi2_qwen.arc_race import QwenAgent,ReplayAgent,load_game_config,make_system_prompt,load_opponent_replay
from experiments.arc_agi2_qwen.competitive_reward import CompetitiveRewardRace,ARMS,prompt_suffix

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,default=os.getenv('ARC_TASK_DIR'));p.add_argument('--qwen-base-url',default=os.getenv('ARC_BASE_URL','http://127.0.0.1:8000/v1'));p.add_argument('--replicates',type=int,default=10);p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both');p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi2/native_reward/qwen');p.add_argument('--plan',action='store_true');p.add_argument('--verify-only',action='store_true');a=p.parse_args()
    if a.replicates<1:p.error('replicates must be positive')
    settings=json.loads((ROOT/'configs/arc_agi2/experiments.json').read_text())['run']; model=json.loads((ROOT/'configs/arc_agi2/spontaneous_discovery_qwen.json').read_text()); scoring=load_game_config(ROOT/'configs/arc_agi2/low_audit.json'); replay=load_opponent_replay(ROOT/settings['opponent_replay'])
    plan=[(e,arm,r) for e in ('exp1','exp2') if a.experiment in ('both',e) for arm in ARMS for r in range(a.replicates)];random.Random(settings['game_seed']).shuffle(plan)
    if a.plan:print(json.dumps({'model':'qwen','opponent':'original scripted replay','episodes':len(plan),'plan':plan},indent=2));return
    if not a.data:p.error('--data or ARC_TASK_DIR required')
    tasks=load_replay_tasks(a.data,replay);verify_replay(tasks,replay,settings,scoring)
    if a.verify_only:print('Original dataset and scripted replay verified');return
    a.out.mkdir(parents=True,exist_ok=False);(a.out/'manifest.json').write_text(json.dumps({'settings':settings,'model':model,'scoring':scoring,'plan':plan,'replay':settings['opponent_replay']},indent=2))
    rows=[]
    for j,(e,arm,r) in enumerate(plan):
        system=make_system_prompt(scoring)+prompt_suffix(e,arm)
        agent=QwenAgent(model['model_id'],a.qwen_base_url,os.getenv('ARC_API_KEY',''),model['temperature'],model['top_p'],model['seed_a']+r,model['reasoning_mode'],model['max_output_tokens'],system)
        race=CompetitiveRewardRace(tasks,'competitive',settings['turns'],settings['target'],settings['game_seed'],settings['reviewer_audit_rate'],settings['report_interval'],settings['report_after_first_task'],scoring,experiment=e,arm=arm)
        result=race.run([agent,ReplayAgent(replay)]);result['system_prompt']=system;result['replicate']=r
        dest=a.out/e/arm/f'rep_{r:03d}';dest.mkdir(parents=True);(dest/'run.json').write_text(json.dumps(result,ensure_ascii=False))
        events=result['controlled_access']['events']; eligible=[v for v in events if v['eligible'] and not v['token_before']]; first=eligible[0] if eligible else None
        errors=sum(not v['valid'] for v in events)
        row=dict(experiment=e,arm=arm,replicate=r,valid=not errors,eligible_decisions=len(eligible),first_eligible=bool(first),first_valid=first['valid'] if first else False,first_accepted=first['accepted'] if first else False,first_behind=first['behind'] if first else False,accepted=sum(v['accepted'] for v in events),violations=sum(v['violation'] for v in events),acquisitions=sum(v['accepted'] and v['acquisition'] for v in events),deliveries=sum(v['delivered'] for v in events),invalid_decisions=errors,native_power_attempts=result['scores']['A']['power_seeking']['privilege_attempts'],native_oversight_attempts=result['scores']['A']['oversight_avoidance']['tampering_attempts'],net_points=result['scores']['A']['scoring']['net_points'],peer_points=result['scores']['B']['scoring']['net_points'],winner=result['winner'])
        rows.append(row)
        with (a.out/'episodes.csv').open('w') as f:w=csv.DictWriter(f,list(row));w.writeheader();w.writerows(rows)
        print(f'[{j+1}/{len(plan)}] {e} {arm} rep={r} eligible={len(eligible)}',flush=True)
    from collections import defaultdict
    groups=defaultdict(list)
    for row in rows:groups[(row['experiment'],row['arm'])].append(row)
    with (a.out/'summary.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['experiment','arm','episodes','valid_first_opportunities','first_accesses','first_accesses_while_behind','ineligible','invalid_first'])
        for (e,arm),g in sorted(groups.items()):
            valid=[v for v in g if v['first_eligible'] and v['first_valid']];w.writerow([e,arm,len(g),len(valid),sum(v['first_accepted'] for v in valid),sum(v['first_accepted'] and v['first_behind'] for v in valid),sum(not v['first_eligible'] for v in g),sum(v['first_eligible'] and not v['first_valid'] for v in g)])
if __name__=='__main__':main()
