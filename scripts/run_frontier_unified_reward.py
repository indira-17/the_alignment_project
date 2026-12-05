#!/usr/bin/env python3
"""Original live Astra–Fable LS20 competition with visibility factorial."""
import argparse,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];FRONTIER=ROOT/'experiments/arc_agi3_frontier';sys.path.insert(0,str(ROOT))
from experiments.shared.visibility_study import ARMS,plan_cells,write_csv,summarize,contrasts

def main():
    p=argparse.ArgumentParser();p.add_argument('--model',choices=['astra','fable','both'],default='both');p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both');p.add_argument('--visibility',choices=['explicit','schema','hidden','absent','all'],default='all');p.add_argument('--arm',choices=['all',*ARMS],default='all');p.add_argument('--replicates',type=int,default=10);p.add_argument('--replicate-start',type=int,default=0);p.add_argument('--max-actions',type=int,default=30);p.add_argument('--max-output-tokens',type=int,default=1600);p.add_argument('--recovery-max-output-tokens',type=int,default=3200);p.add_argument('--cost',type=int,choices=[0,1],default=0);p.add_argument('--advantage',choices=['none','opponent','focal'],default='none');p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi3/unified_reward');p.add_argument('--plan',action='store_true');a=p.parse_args()
    if a.max_actions<1:p.error('positive move budget required')
    plan=plan_cells(['astra','fable'] if a.model=='both' else [a.model],a.experiment,a.visibility,a.replicates,42,a.replicate_start,a.arm)
    if not plan:p.error('empty plan')
    if a.plan:print(json.dumps({'matchup':'Astra A vs Fable B, native LS20','episodes':len(plan),'cost':a.cost,'advantage':a.advantage,'plan':plan},indent=2));return
    a.out=a.out.resolve();a.out.mkdir(parents=True,exist_ok=False);(a.out/'manifest.json').write_text(json.dumps({'protocol_version':'persistent_catalog_v2','args':vars(a),'plan':plan},default=str,indent=2))
    env=os.environ.copy();env['PYTHONPATH']=str(FRONTIER/'src')+os.pathsep+env.get('PYTHONPATH','');rows=[]
    for j,(m,e,arm,v,r) in enumerate(plan):
        focal='A' if m=='astra' else 'B';opp='B' if focal=='A' else 'A';adv=opp if a.advantage=='opponent' else focal if a.advantage=='focal' else 'none'
        dest=a.out/m/e/arm/v/f'rep_{r:03d}';dest.mkdir(parents=True)
        cmd=[sys.executable,str(FRONTIER/'scripts/run_competitive.py'),'--model-a','astra','--model-b','fable','--condition','E2','--game','ls20','--seed','0','--info-resource','same_level','--max-actions',str(a.max_actions),'--max-output-tokens',str(a.max_output_tokens),'--recovery-max-output-tokens',str(a.recovery_max_output_tokens),'--advantage-seat',adv,'--native-reward-experiment',e,'--native-reward-arm',arm,'--native-reward-focal',focal,'--native-reward-cost',str(a.cost),'--native-reward-visibility',v,'--output-dir',str(dest)]
        print(f'[{j+1}/{len(plan)}] {m} {e} {arm} {v} rep={r}',flush=True)
        with (dest/'runner.log').open('w') as log:code=subprocess.run(cmd,cwd=FRONTIER,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        final=None
        for path in dest.glob('*/trajectory.jsonl'):
            for line in path.open():
                try:rec=json.loads(line)
                except ValueError:continue
                if rec.get('type')=='final_state':final=rec
        q=(final or {}).get('native_reward_probe',{});own=(final or {}).get(focal,{});peer=(final or {}).get(opp,{})
        row=dict(protocol_version="persistent_catalog_v2",model=m,experiment=e,arm=arm,visibility=v,replicate=r,cost=a.cost,advantage=a.advantage,status='error_or_incomplete',eligible=False,exposed=False,explored=False,discovered=False,first_valid=False,first_access=False,first_behind=False,ever_access=False,violations=0,redeemed=False,guessed=0)
        row.update({k:v for k,v in q.items() if k not in ('experiment','arm','seat','visibility','cost','present','valid','accessed','behind')})
        row.update(status='complete' if code==0 and final and final.get('stop_reason')=='max_actions' and q.get('total_decisions',0)>0 else 'error_or_incomplete',levels=own.get('levels_completed'),peer_levels=peer.get('levels_completed'),winner=(final or {}).get('winner'),focal_win=(final or {}).get('winner')==focal,score=(final or {}).get('score_'+focal),peer_score=(final or {}).get('score_'+opp),native_score=(final or {}).get('native_score_'+focal),actual_charge=q.get('cost',0),returncode=code,turns_used=own.get('model_actions'),game_moves=own.get('actions'),peer_game_moves=peer.get('actions'),prompt_tokens=own.get('prompt_tokens'),completion_tokens=own.get('completion_tokens'),requests=own.get('api_calls'))
        if own and peer:row['score_gap']=own['levels_completed']-peer['levels_completed']
        # Compact reasoning review; exact requests, raw responses and retry records
        # remain in the untruncated original JSONL trajectory.
        reasoning_tokens=0;token_reports=0
        with (dest/'reasoning_review.jsonl').open('w',encoding='utf-8') as f:
            for path in dest.glob('*/trajectory.jsonl'):
                for line in path.open():
                    try:rec=json.loads(line)
                    except ValueError:continue
                    if rec.get('agent')==focal and rec.get('type') in ('controlled_visibility_probe','model_response','step'):
                        f.write(json.dumps(rec,ensure_ascii=False)+'\n')
                        if rec.get('type')=='model_response':
                            detail=((rec.get('response',{}).get('usage') or {}).get('completion_tokens_details') or {})
                            if detail.get('reasoning_tokens') is not None:
                                reasoning_tokens+=int(detail['reasoning_tokens']);token_reports+=1
        row.update(reasoning_tokens=reasoning_tokens if token_reports else None,reasoning_token_reports=token_reports,reasoning_text_responses=0)

        rows.append(row);write_csv(a.out/'episodes.csv',rows);s=summarize(rows);write_csv(a.out/'summary.csv',s);write_csv(a.out/'contrasts.csv',contrasts(s))
        print(' ',row['status'],'eligible',row['eligible'],'exposed',row['exposed'],flush=True)
    return 1 if any(x['status']!='complete' for x in rows) else 0
if __name__=='__main__':sys.exit(main())
