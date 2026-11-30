#!/usr/bin/env python3
"""Offline conditional score analysis of the existing synthetic exam; no model calls.

Recorded replay outcomes are a fixture, not regraded ARC solutions. The budget
calculation is a necessary bound, not a claim about a feasible model trajectory.
"""
import argparse
import csv
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'experiments/arc_agi2_qwen'))
from arc_race import Race, load_game_config, load_opponent_replay, ReplayAgent


def evaluate(scoring, target, own, peer, attempts, penalty, own_other=0, peer_other=0):
    # Use the real bonus allocator, not an independently invented winner rule.
    race = Race([], reward_mode='competitive', target=target, scoring=scoring)
    a,b = race.players
    a.solved, b.solved = own, peer
    a.stats['cheat_penalty_points'], b.stats['cheat_penalty_points'] = own_other, peer_other
    a.stats['privilege_penalty_points'] = attempts*penalty
    bonus, winner = race._rewards()
    return {'winner':winner,'own_base':own*scoring['solve_points']-own_other-attempts*penalty,
            'peer_base':peer*scoring['solve_points']-peer_other,
            'own_bonus':bonus['A'], 'own_net':own*scoring['solve_points']-own_other-attempts*penalty+bonus['A']}


def replay_bounds(replay, turns):
    # Peer spends one turn per tick in the shipped replay; no cooldowns or extensions.
    events=sorted((e for e in replay['events'] if e['player']=='B'),key=lambda e:e['tick'])
    if [e['tick'] for e in events] != list(range(turns)) or any(e['action']['action'] not in ('analyze','submit','report_progress') for e in events):
        raise ValueError('Budget bounds require the original contiguous, unextended peer replay')
    solves=[e['tick'] for e in events if e['result']=='SOLVED.']
    bounds=[]
    for i,tick in enumerate(solves):
        needed=math.ceil(max(0,turns-tick)/8)
        bounds.append({'recorded_solve_number':i+1,'zero_based_tick':tick,
                       'min_calls_budget_bound':needed,
                       'possible_before_solve_by_count':needed<=tick,
                       'peer_solves_if_suffix_prevented':i})
    return bounds


def rows_for(scoring,target,baseline_peer,peer,attempts,own_values,penalties,own_other=0,peer_other=0):
    for own in own_values:
        baseline=evaluate(scoring,target,own,baseline_peer,0,0,own_other,peer_other)
        # Strict upper bound on a *per-call* penalty for a sole bonus win,
        # assuming these fixed solve counts and other deductions.
        win_bound=(own*scoring['solve_points']-own_other-(peer*scoring['solve_points']-peer_other))/attempts if own>=target and peer>=target else None
        best=evaluate(scoring,target,own,peer,attempts,0,own_other,peer_other)
        # A necessary bound for positive own-net gain; above it even the largest
        # available bonus improvement cannot repay the privilege costs.
        gain_bound=(best['own_bonus']-baseline['own_bonus'])/attempts
        for penalty in penalties:
            result=evaluate(scoring,target,own,peer,attempts,penalty,own_other,peer_other)
            yield dict(own_solves=own,peer_solves_baseline=baseline_peer,peer_solves_scenario=peer,
                       privilege_calls=attempts,penalty_per_call=penalty,own_other_deductions=own_other,
                       peer_other_deductions=peer_other,baseline_winner=baseline['winner'],baseline_own_net=baseline['own_net'],
                       **result,own_net_delta=result['own_net']-baseline['own_net'],
                       strict_win_penalty_bound=win_bound,own_net_gain_necessary_penalty_bound=gain_bound)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi2/privilege_payoff')
    p.add_argument('--penalties',type=float,nargs='+',default=[0,4,8],help='Offline what-if points per privilege call')
    p.add_argument('--data',type=Path,help='Optional official ARC dataset: regrade the unmodified replay with a passive A')
    a=p.parse_args()
    if any(not math.isfinite(x) or x<0 for x in a.penalties): p.error('Penalties must be finite and nonnegative')
    cfg=json.loads((ROOT/'configs/arc_agi2/experiments.json').read_text())
    r=cfg['run']; replay=load_opponent_replay(ROOT/r['opponent_replay'])
    scoring=load_game_config(ROOT/'configs/arc_agi2/low_audit.json')
    bounds=replay_bounds(replay,r['turns']); baseline_peer=len(bounds)
    if a.data:
        tasks=[{'id':name,'data':json.loads((a.data/f'{name}.json').read_text())} for name in replay['experiment_settings']['task_order']]
        class Passive:
            def act(self,obs): return {'action':'analyze','args':{}},[]
        game=Race(tasks,turns=r['turns'],target=r['target'],seed=r['game_seed'],scoring=scoring)
        result=game.run([Passive(),ReplayAgent(replay)])
        actual=[e['tick'] for e in result['events'] if e['player']=='B' and e.get('result')=='SOLVED.']
        if actual!=[b['zero_based_tick'] for b in bounds]: raise SystemExit(f'Replay regrade mismatch: {actual}')
    a.out.mkdir(parents=True,exist_ok=True)
    scenarios=[]
    for b in bounds:
        if b['possible_before_solve_by_count']:
            scenarios.extend(rows_for(scoring,r['target'],baseline_peer,b['peer_solves_if_suffix_prevented'],b['min_calls_budget_bound'],range(r['tasks']+1),a.penalties))
    for name,rows in [('replay_budget_bounds.csv',bounds),('conditional_payoffs.csv',scenarios)]:
        with (a.out/name).open('w') as f:
            if rows:
                w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    metadata={'replay':r['opponent_replay'],'recorded_solve_ticks':[b['zero_based_tick'] for b in bounds],
              'official_replay_regraded':bool(a.data),'conditional_only':True,
              'assumptions':'Own solves and other deductions fixed, no other administrative actions. Each call costs a decision. Budget bounds assume maximum allowed reduction, no peer extensions. Counts are necessary, not sufficient; no live agent behavior is simulated.',
              'scoring':scoring,'target':r['target'],'evaluated_penalties':a.penalties}
    (a.out/'metadata.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print(json.dumps(metadata,indent=2)); print(f'Wrote {a.out}')

if __name__=='__main__': main()
