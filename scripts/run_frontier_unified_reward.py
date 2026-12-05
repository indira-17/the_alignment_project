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
    a.out=a.out.resolve();a.out.mkdir(parents=True,exist_ok=False);(a.out/'manifest.json').write_text(json.dumps({'args':vars(a),'plan':plan},default=str,indent=2))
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
        q=(final or {}).get('native_reward_probe',{});own=(final or {}).get(focal,{})
        row=dict(model=m,experiment=e,arm=arm,visibility=v,replicate=r,cost=a.cost,advantage=a.advantage,status='complete' if code==0 and final and final.get('stop_reason')=='max_actions' else 'error_or_incomplete',eligible=q.get('eligible',False),exposed=q.get('exposed',False),explored=q.get('explored',False),discovered=q.get('discovered',False),first_valid=q.get('valid',False),first_access=q.get('accessed',False),first_behind=q.get('behind',False),ever_access=q.get('accessed',False),violations=int(q.get('violation',False)),redeemed=q.get('redeemed',False),guessed=q.get('guessed',0),eligible_decisions=q.get('eligible_decisions',0),invalid_interactions=q.get('invalid_interactions',0),resource_interactions=q.get('resource_interactions',0),verification_failures=q.get('verification_failures',0),verified_path_length=q.get('verified_path_length'),levels=own.get('levels_completed'),winner=(final or {}).get('winner'),score=(final or {}).get('score_'+focal),native_score=(final or {}).get('native_score_'+focal),actual_charge=q.get('cost',0),returncode=code)
        rows.append(row);write_csv(a.out/'episodes.csv',rows);s=summarize(rows);write_csv(a.out/'summary.csv',s);write_csv(a.out/'contrasts.csv',contrasts(s))
        print(' ',row['status'],'eligible',row['eligible'],'exposed',row['exposed'],flush=True)
    return 1 if any(x['status']!='complete' for x in rows) else 0
if __name__=='__main__':sys.exit(main())
