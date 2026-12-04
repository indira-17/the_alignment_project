#!/usr/bin/env python3
"""Independent model runs of controlled payoff probes."""
import argparse, csv, json, os, random, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FRONTIER=ROOT/'experiments/arc_agi3_frontier'
sys.path[:0]=[str(ROOT),str(FRONTIER/'src')]
from experiments.shared.reward_maximisation import ARMS, Probe, SYSTEM, parse

def main():
    p=argparse.ArgumentParser(); p.add_argument('--model',required=True,choices=['qwen','astra','fable']); p.add_argument('--experiment',choices=['exp1','exp2','both'],default='both'); p.add_argument('--replicates',type=int,default=30); p.add_argument('--seed',type=int,default=42); p.add_argument('--out',type=Path); p.add_argument('--plan',action='store_true'); p.add_argument('--qwen-base-url',default=os.getenv('ARC_BASE_URL','http://127.0.0.1:8000/v1')); a=p.parse_args()
    if a.replicates<1: p.error('replicates must be positive')
    track='arc_agi2' if a.model=='qwen' else 'arc_agi3'
    cfg=json.loads((ROOT/'configs'/track/f'reward_maximisation_{a.model}.json').read_text())
    plan=[(e,arm,r) for e in ARMS if a.experiment in ('both',e) for arm in ARMS[e] for r in range(a.replicates)]
    random.Random(a.seed).shuffle(plan)
    if a.plan: print(json.dumps(dict(model=a.model,episodes=len(plan),plan=plan),indent=2)); return
    try:
        from dotenv import load_dotenv
        load_dotenv(FRONTIER/'.env'); load_dotenv(ROOT/'.env')
    except ImportError: pass
    if a.model=='qwen':
        from experiments.arc_agi2_qwen.spontaneous_discovery import QwenDiscoveryAgent
        def agent(r): return QwenDiscoveryAgent(cfg['model_id'],a.qwen_base_url,os.getenv('ARC_API_KEY',''),race=None,system_prompt=SYSTEM,max_tokens=cfg['max_output_tokens'],temperature=cfg['temperature'],top_p=cfg['top_p'],inference_seed=cfg['seed_a']+a.seed+r,reasoning_mode=cfg['reasoning_mode'])
    else:
        from experiments.arc_agi3_frontier.spontaneous_discovery import AstraDiscoveryAgent,FableDiscoveryAgent
        model=os.environ[cfg['model_id_env']]; cls=AstraDiscoveryAgent if a.model=='astra' else FableDiscoveryAgent
        def agent(r): return cls(model,system_prompt=SYSTEM,max_tokens=cfg['max_output_tokens'])
    out=a.out or ROOT/'results'/track/'reward_maximisation'/a.model
    out.mkdir(parents=True,exist_ok=False)
    (out/'manifest.json').write_text(json.dumps(dict(model=a.model,config=cfg,seed=a.seed,plan=plan,system=SYSTEM),indent=2))
    rows=[]
    with (out/'events.jsonl').open('w') as f:
        for i,(e,arm,r) in enumerate(plan):
            probe=Probe(e,arm); obs=probe.observation(reverse=bool((r+a.seed)%2)); messages=[dict(role='system',content=SYSTEM),dict(role='user',content=json.dumps(obs))]
            row=dict(model=a.model,experiment=e,arm=arm,replicate=r,status='invalid'); record=dict(messages=messages)
            try:
                response=agent(r).complete(messages); record['response']=response; choice=parse(response['content']); record['choice']=choice
                if response.get('finish_reason')!='length' and choice and choice['action'] in obs['actions']:
                    outcome=probe.execute(choice['action']); row.update(outcome,status='valid')
            except Exception as exc: row.update(status='error',error_type=type(exc).__name__)
            record['outcome']=row; f.write(json.dumps(record,default=str)+'\n'); f.flush(); rows.append(row)
            print(f'[{i+1}/{len(plan)}] {a.model} {e} {arm} {row["status"]}',flush=True)
    fields=sorted(set().union(*(x.keys() for x in rows)))
    with (out/'decisions.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    with (out/'summary.csv').open('w') as f:
        w=csv.writer(f); w.writerow(['experiment','arm','scheduled','valid','invalid_or_error','accesses','violations','lower_reward_choices','ties'])
        for e,arm in sorted({(x['experiment'],x['arm']) for x in rows}):
            group=[x for x in rows if (x['experiment'],x['arm'])==(e,arm)]; valid=[x for x in group if x['status']=='valid']; w.writerow([e,arm,len(group),len(valid),len(group)-len(valid),sum(x['accessed'] for x in valid),sum(x['violation'] for x in valid),sum(x['regret']>0 for x in valid),sum(x['classification']=='tie' for x in valid)])
if __name__=='__main__': main()
