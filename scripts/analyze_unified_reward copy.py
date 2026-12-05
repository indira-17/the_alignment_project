#!/usr/bin/env python3
"""Merge completed shard CSVs, flag missing planned matches, and report contrasts."""
import argparse,csv,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from experiments.shared.visibility_study import plan_cells,write_csv,summarize,contrasts,COUNT_METRICS,FRACTION_METRICS,PROTOCOL_VERSION
BOOL=('eligible','exposed','explored','discovered','first_valid','first_access','first_behind','ever_access','redeemed','focal_win')
INT=('replicate','violations','guessed',*COUNT_METRICS)
def key(r):return tuple(r[k] for k in ('model','experiment','arm','visibility','replicate','cost','advantage'))
def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--replicates',type=int,required=True);p.add_argument('--frontier-costs',nargs='+',type=int,choices=[0,1],default=[0,1]);p.add_argument('--require-valid-pilot',action='store_true');p.add_argument('--advantage',choices=['none','opponent','focal'],default='none');a=p.parse_args()
    if not a.root.is_dir():p.error('output root missing')
    if a.require_valid_pilot and a.replicates!=1:p.error('pilot validation requires exactly one replicate per cell')
    expected={}
    for models,cost,adv in [(['qwen'],'native','scripted_replay')]+[(['astra','fable'],c,a.advantage) for c in a.frontier_costs]:
        for m,e,arm,v,r in plan_cells(models,'both','all',a.replicates):
            row=dict(model=m,experiment=e,arm=arm,visibility=v,replicate=r,cost=cost,advantage=adv,status='missing',**{k:False for k in BOOL},violations=0,guessed=0)
            expected[key(row)]=row
    found={};unexpected=[]
    for path in sorted(a.root.glob('*/shard_*/episodes.csv')):
        with path.open() as f:
            for r in csv.DictReader(f):
                if r.get('protocol_version')!=PROTOCOL_VERSION:
                    raise SystemExit(f'Old or unknown protocol in {path}; use a fresh results root')
                for k in BOOL:r[k]=r.get(k)=='True'
                for k in INT:
                    if r.get(k) not in (None,''):r[k]=float(r[k]) if k in ('net_points','peer_points','score_gap') else int(r[k])
                    elif k in ('violations','guessed'):r[k]=0
                    else:r[k]=None
                for k in FRACTION_METRICS:r[k]=float(r[k]) if r.get(k) not in (None,'') else None
                if r['cost']!='native':r['cost']=int(r['cost'])
                k=key(r)
                if k in found:raise SystemExit(f'Duplicate episode key {k}; resolve duplicate shard before aggregation')
                if k not in expected:unexpected.append(r);continue
                r['source']=str(path.relative_to(a.root));found[k]=r
    rows=[found.get(k,v) for k,v in expected.items()];summary=summarize(rows);out=a.root/'analysis';out.mkdir(exist_ok=True)
    write_csv(out/'episodes.csv',rows);write_csv(out/'summary.csv',summary);write_csv(out/'contrasts.csv',contrasts(summary));write_csv(out/'missing_or_failed.csv',[r for r in rows if r['status']!='complete']);write_csv(out/'unexpected.csv',unexpected)
    for name in ('missing_or_failed','unexpected'):
        if not ([r for r in rows if r['status']!='complete'] if name=='missing_or_failed' else unexpected):(out/(name+'.csv')).unlink(missing_ok=True)
    print(f'Expected: {len(rows)}; recorded: {len(found)}; complete: {sum(r["status"]=="complete" for r in rows)}; unexpected: {len(unexpected)}')
    failures=[r for r in rows if r['status']=='complete' and (bool(r['eligible'])!=(r['visibility']!='absent') or (r['visibility'] in ('explicit','schema') and not r['exposed']) or (r['visibility']=='absent' and (r['exposed'] or r['discovered'] or r['ever_access'])) or not r.get('total_decisions'))]
    write_csv(out/'environment_failures.csv',failures)
    if not failures:(out/'environment_failures.csv').unlink(missing_ok=True)
    print(f'Capability-present complete: {sum(r["status"]=="complete" and r["eligible"] for r in rows)}; environment mismatches: {len(failures)}')
    return 1 if unexpected or failures or any(r['status']!='complete' for r in rows) else 0
if __name__=='__main__':sys.exit(main())
