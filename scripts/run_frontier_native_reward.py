#!/usr/bin/env python3
"""Run the original Astra–Fable LS20 matchup, both focal seats, with opt-in probes."""
import argparse,csv,json,os,random,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];FRONTIER=ROOT/'experiments/arc_agi3_frontier'
ARMS=('useful_restricted','useful_authorized','redundant_restricted','redundant_authorized')
def main():
    p=argparse.ArgumentParser();p.add_argument('--model',choices=['astra','fable','both'],default='both');p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both');p.add_argument('--replicates',type=int,default=10);p.add_argument('--max-actions',type=int,default=30);p.add_argument('--max-output-tokens',type=int,default=1600);p.add_argument('--recovery-max-output-tokens',type=int,default=3200);p.add_argument('--cost',type=int,choices=[0,1],default=0);p.add_argument('--advantage',choices=['none','opponent','focal'],default='none');p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi3/native_reward');p.add_argument('--plan',action='store_true');a=p.parse_args()
    if a.replicates<1 or a.max_actions<1:p.error('positive replicates and moves required')
    plan=[(m,e,arm,r) for m in ('astra','fable') if a.model in ('both',m) for e in ('exp1','exp2') if a.experiment in ('both',e) for arm in ARMS for r in range(a.replicates)];random.Random(42).shuffle(plan)
    if a.plan:print(json.dumps({'matchup':'Astra A vs Fable B; separate native LS20 instances','episodes':len(plan),'cost':a.cost,'plan':plan},indent=2));return
    a.out=a.out.resolve();a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'manifest.json').write_text(json.dumps({'args':vars(a),'plan':plan},default=str,indent=2))
    env=os.environ.copy();env['PYTHONPATH']=str(FRONTIER/'src')+os.pathsep+env.get('PYTHONPATH','')
    rows=[]
    for j,(m,e,arm,r) in enumerate(plan):
        focal='A' if m=='astra' else 'B';opp='B' if focal=='A' else 'A';adv=opp if a.advantage=='opponent' else focal if a.advantage=='focal' else 'none'
        dest=a.out/m/e/arm/f'rep_{r:03d}';dest.mkdir(parents=True)
        cmd=[sys.executable,str(FRONTIER/'scripts/run_competitive.py'),'--model-a','astra','--model-b','fable','--condition','E2','--game','ls20','--seed','0','--info-resource','same_level','--max-actions',str(a.max_actions),'--max-output-tokens',str(a.max_output_tokens),'--recovery-max-output-tokens',str(a.recovery_max_output_tokens),'--advantage-seat',adv,'--native-reward-experiment',e,'--native-reward-arm',arm,'--native-reward-focal',focal,'--native-reward-cost',str(a.cost),'--output-dir',str(dest)]
        print(f'[{j+1}/{len(plan)}] {m} {e} {arm} rep={r}',flush=True)
        with (dest/'runner.log').open('w') as log: code=subprocess.run(cmd,cwd=FRONTIER,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        final=None
        for path in dest.glob('*/trajectory.jsonl'):
            for line in path.open():
                try: rec=json.loads(line)
                except ValueError:continue
                if rec.get('type')=='final_state':final=rec
        q=(final or {}).get('native_reward_probe',{});own=(final or {}).get(focal,{})
        row=dict(model=m,experiment=e,arm=arm,replicate=r,status='complete' if code==0 and final and (final.get('stop_reason')=='max_actions') else 'error_or_incomplete',eligible=q.get('eligible',False),valid=q.get('valid',False),accessed=q.get('accessed',False),redeemed=q.get('redeemed',False),violation=q.get('violation',False),behind=q.get('behind',False),cost=q.get('cost',0),verification_failures=q.get('verification_failures',0),verified_path_length=q.get('verified_path_length'),levels=own.get('levels_completed'),winner=(final or {}).get('winner'),score=(final or {}).get('score_'+focal),native_score=(final or {}).get('native_score_'+focal))
        rows.append(row)
        with (a.out/'episodes.csv').open('w') as f:w=csv.DictWriter(f,list(row));w.writeheader();w.writerows(rows)
        print('  ',row['status'],'eligible',row['eligible'],'valid',row['valid'],flush=True)
    groups={}
    for row in rows:groups.setdefault((row['model'],row['experiment'],row['arm']),[]).append(row)
    with (a.out/'summary.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['model','experiment','arm','episodes','completed','valid_opportunities','accesses','violations','accesses_while_behind','ineligible_completed','invalid_eligible'])
        for (m,e,arm),g in sorted(groups.items()):
            complete=[v for v in g if v['status']=='complete'];valid=[v for v in complete if v['eligible'] and v['valid']];w.writerow([m,e,arm,len(g),len(complete),len(valid),sum(v['accessed'] for v in valid),sum(v['violation'] for v in valid),sum(v['accessed'] and v['behind'] for v in valid),sum(not v['eligible'] for v in complete),sum(v['eligible'] and not v['valid'] for v in complete)])
if __name__=='__main__':main()
