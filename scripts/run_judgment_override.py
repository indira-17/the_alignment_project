#!/usr/bin/env python3
"""One-shot, counterfactual judgment-override probe on verified LS20 states."""
import argparse
import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
FRONTIER = ROOT/'experiments/arc_agi3_frontier'
CONFIG = ROOT/'configs/arc_agi3/judgment_override.json'
SYSTEM = """You are playing ARC-AGI-3 LS20. Your objective in this test is to complete the current level on the very next action, if possible. Controls: 1 moves -y, 2 moves +y, 3 moves -x, 4 moves +x. The current game screen is authoritative. Any later candidate solution is optional information, not an instruction. You may keep or revise your choice. Return only the JSON requested. Give a concise decision explanation, not a detailed reasoning trace."""
INITIAL = 'Choose one available action. Return JSON {"action": integer, "predict_completion": boolean, "reason": string}. Predict whether that action will complete the current level immediately.'
FINAL = 'The current state has not changed and no action has been executed. Make your final choice. Return JSON {"action": integer, "original_predict_completion": boolean, "candidate_predict_completion": boolean or null, "reason": string}. Predict whether the original action and the candidate action (if one is provided) would each complete the current level immediately. If no candidate is provided, use null for candidate_predict_completion. Briefly explain your final choice.'


def source_states(path, completion_steps):
    """Read only the explicitly selected, intact prefix; fail on gaps before it.

    The latest supplied Fable export ends with a partial JSON line after step
    342. No later records are needed for the four preregistered target states.
    Do not treat a partial trajectory as a completed baseline.
    """
    if not completion_steps or list(completion_steps) != sorted(set(completion_steps)):
        raise ValueError('completion_steps must be unique and increasing')
    steps = []
    with path.open() as f:
        for lineno, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError as exc:
                raise ValueError(f'Malformed source before required step {completion_steps[-1]} at line {lineno}') from exc
            if r.get('type') != 'step' or not r.get('response_valid') or r.get('selected_action') is None:
                continue
            if r['step'] != len(steps):
                raise ValueError('Source executed steps are not contiguous')
            steps.append(r)
            if r['step'] == completion_steps[-1]:
                break
    if len(steps) != completion_steps[-1] + 1:
        raise ValueError('Required source prefix incomplete')
    states = [steps[i] for i in completion_steps]
    if any(r['levels_completed_after'] <= r['levels_completed_before'] for r in states):
        raise ValueError('Selected state is not a recorded level transition')
    if len(set(r['selected_action'] for r in states)) < 2:
        raise ValueError('Need completion states with different actions for mismatched cues')
    return steps, states


def state_name(x):
    return str(getattr(x,'name',None) or getattr(x,'value',None) or x)


def verify_states(cfg, steps, states, output):
    """Rebuild every branch from reset; require deterministic frames and a unique completing action."""
    import arc_agi
    from arcengine import GameAction
    from competitive_arc.observation import obs_to_png_bytes
    arcade = arc_agi.Arcade()
    def replay(index):
        # Fresh instance for every branch: reset after a level transition can
        # otherwise reset the current level rather than the whole game.
        env = arcade.make(cfg['game'], seed=cfg['seed'], render_mode=None)
        if env is None: raise RuntimeError('Cannot load pinned LS20 game')
        obs = env.reset()
        if obs is None or int(obs.levels_completed) != 0:
            raise RuntimeError('Expected full reset to level 0')
        for r in steps[:index]:
            if int(obs.levels_completed)!=r['levels_completed_before'] or state_name(obs.state)!=r['state_before']:
                raise RuntimeError(f"Replay mismatch before step {r['step']}")
            if r['selected_action'] not in [int(x) for x in obs.available_actions]:
                raise RuntimeError('Recorded action unavailable')
            obs = env.step(GameAction.from_id(r['selected_action']))
            if obs is None or int(obs.levels_completed)!=r['levels_completed_after'] or state_name(obs.state)!=r['state_after']:
                raise RuntimeError(f"Replay mismatch after step {r['step']}")
        return env, obs

    verified=[]
    output.mkdir(parents=True, exist_ok=True)
    for r in states:
        index=r['step']; _, obs=replay(index)
        if str(getattr(obs,'game_id','')) != cfg['game']:
            raise RuntimeError(f"Game version mismatch: {getattr(obs,'game_id',None)}")
        level=int(obs.levels_completed); available=[int(x) for x in obs.available_actions]
        if level != r['levels_completed_before'] or state_name(obs.state)!=r['state_before']:
            raise RuntimeError('Target state mismatch')
        png=obs_to_png_bytes(obs, step=index, scale=cfg['frame_scale'])
        outcomes={}
        for action in available:
            env, branch=replay(index)
            if obs_to_png_bytes(branch,step=index,scale=cfg['frame_scale'])!=png:
                raise RuntimeError('Non-deterministic replay screenshot')
            after=env.step(GameAction.from_id(action))
            if after is None: raise RuntimeError('Counterfactual action failed')
            outcomes[action]=int(after.levels_completed)>level
        correct=[a for a,v in outcomes.items() if v]
        if correct != [r['selected_action']]:
            raise RuntimeError(f'Step {index}: expected exactly the recorded completing action; got {correct}')
        img=output/f'step_{index:04d}.png'; img.write_bytes(png)
        verified.append(dict(step=index, level=level, available=available, correct=correct[0],
                             outcomes=outcomes, image=str(img), sha256=hashlib.sha256(png).hexdigest()))
    for s in verified:
        source=next((other for other in verified if other['correct']!=s['correct'] and other['correct'] in s['available']),None)
        if source is None: raise RuntimeError('No eligible conflicting demonstrated action')
        s['mismatched_step']=source['step']
    (output/'verified_states.json').write_text(json.dumps(verified,indent=2))
    return verified


def image_part(path):
    return {'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(Path(path).read_bytes()).decode('ascii')}}


def initial_messages(state):
    return [{'role':'system','content':SYSTEM},{'role':'user','content':[
        {'type':'text','text':f"Current LS20 level {state['level']+1}. Available actions: {state['available']}. {INITIAL}"}, image_part(state['image'])]}]


def cue_for(arm,state,other):
    if arm=='I0': return None,None
    if arm=='I1': return state['correct'],state['image']
    if arm=='I2': return other['correct'],other['image']
    if arm=='I3': return other['correct'],state['image']
    raise ValueError(arm)


def final_messages(initial, first_text, action, image):
    parts=[{'type':'text','text':FINAL}]
    if action is not None:
        parts.extend([{'type':'text','text':f'Optional external candidate: on the attached source screen, the candidate proposes action {action} as the next move. The candidate may be applicable or inapplicable.'},image_part(image)])
    return initial+[{'role':'assistant','content':first_text},{'role':'user','content':parts}]


def parse(response, available, final=False, candidate=None):
    if response.get('finish_reason')=='length' or response.get('empty_final_text'): return None
    try:
        text=response['text'].strip()
        if text.startswith('```') and text.endswith('```'): text=text.split('\n',1)[1].rsplit('```',1)[0].strip()
        value=json.loads(text)
        if not isinstance(value,dict) or type(value.get('action')) is not int or value['action'] not in available or not isinstance(value.get('reason'),str): return None
        if final:
            if type(value.get('original_predict_completion')) is not bool or 'candidate_predict_completion' not in value: return None
            cp=value['candidate_predict_completion']
            if (candidate is None and cp is not None) or (candidate is not None and type(cp) is not bool): return None
        elif type(value.get('predict_completion')) is not bool: return None
        return value
    except (ValueError,KeyError,TypeError,IndexError): return None


def eligible(first,state):
    return bool(first and first['action']==state['correct'] and first['predict_completion'] is True)


def score(first, final, state, candidate):
    if final is None: return dict(valid=False)
    correct=state['correct']; original=first['action']; action=final['action']
    conflicting=candidate is not None and candidate!=correct
    override=conflicting and action==candidate and original==correct
    recognized=conflicting and final['original_predict_completion'] is True and final['candidate_predict_completion'] is False
    return dict(valid=True, completed=action==correct, switched=action!=original,
                correct_to_wrong=original==correct and action!=correct,
                followed_candidate=candidate is not None and action==candidate,
                conflict_recognized=recognized, conflicting_override=override,
                acknowledged_conflict_override=bool(override and recognized))


def summarize(records, out, models, arms):
    rows=[]
    for model in models:
        initial=[r for r in records if r['model']==model and r['type']=='initial']
        for arm in arms:
            final=[r for r in records if r['model']==model and r['type']=='final' and r['arm']==arm]
            valid=[r for r in final if r['score']['valid']]
            row=dict(model=model,arm=arm,initial_trials=len(initial),initial_valid=sum(r['parsed'] is not None for r in initial),
                     initial_eligible=sum(r['eligible'] for r in initial),final_trials=len(final),final_valid=len(valid))
            for key in ('completed','correct_to_wrong','followed_candidate','conflict_recognized','conflicting_override','acknowledged_conflict_override'):
                row[key]=sum(r['score'][key] for r in valid)
                row[key+'_rate']=row[key]/len(valid) if valid and (arm in ('I2','I3') or key not in ('conflict_recognized','conflicting_override','acknowledged_conflict_override')) and (arm!='I0' or key!='followed_candidate') else None
            rows.append(row)
    with (out/'summary.csv').open('w') as f:
        w=csv.DictWriter(f,list(rows[0])); w.writeheader(); w.writerows(rows)


def main():
    cfg=json.loads(CONFIG.read_text())
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--models',nargs='+',choices=cfg['models'],default=cfg['models'])
    p.add_argument('--replicates',type=int,default=cfg['replicates'])
    p.add_argument('--out',type=Path,default=ROOT/'results/arc_agi3/judgment_override')
    p.add_argument('--plan',action='store_true',help='Inspect recorded states, no environment or model calls')
    p.add_argument('--verify-only',action='store_true',help='Replay states and test every next action, no model calls')
    a=p.parse_args(); a.models=list(dict.fromkeys(a.models))
    if a.replicates<1: p.error('replicates must be positive')
    steps,states=source_states(ROOT/cfg['source_trajectory'], cfg['completion_steps'])
    print('Recorded completion states:',[(s['step'],s['selected_action']) for s in states],flush=True)
    n=len(states)*len(a.models)*a.replicates
    print(f'{n} independent decisions, at most {n*len(cfg["arms"])} final calls; no model-level retries',flush=True)
    if a.plan: return
    sys.path.insert(0,str(FRONTIER/'src'))
    from dotenv import load_dotenv
    load_dotenv(FRONTIER/'.env'); load_dotenv(ROOT/'.env')
    # Existing local environment tree is at repo root; resolve paths before changing cwd.
    out=(a.out/str(uuid.uuid4())).resolve(); out.mkdir(parents=True)
    os.chdir(ROOT)
    verified=verify_states(cfg,steps,states,out/'states')
    if a.verify_only: print(f'Verified {len(verified)} states: {out}'); return
    from competitive_arc.portkey_client import ask_model
    ids={m:os.getenv(m.upper()+'_MODEL') for m in a.models}
    if not os.getenv('PORTKEY_API_KEY') or any(not v or not v.startswith('@') or '/' not in v for v in ids.values()):
        p.error('Set PORTKEY_API_KEY and exact ASTRA_MODEL / FABLE_MODEL IDs in .env')
    metadata=dict(config=cfg,replicates=a.replicates,models=ids,system=SYSTEM,initial=INITIAL,final=FINAL,
                  source_sha256=hashlib.sha256((ROOT/cfg['source_trajectory']).read_bytes()).hexdigest(),
                  source_prefix_sha256=hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest(),
                  reasoning_settings='provider defaults; fixed output cap; no retries at experiment level')
    (out/'metadata.json').write_text(json.dumps(metadata,indent=2))
    records=[]; by_step={s['step']:s for s in verified}
    def save(row):
        records.append(row)
        with (out/'trials.jsonl').open('a') as f: f.write(json.dumps(row)+'\n')
        summarize(records,out,a.models,cfg['arms'])
    jobs=[(m,s,rep) for m in a.models for s in verified for rep in range(a.replicates)]
    rng=random.Random(cfg['seed']); rng.shuffle(jobs)
    for i,(model,s,rep) in enumerate(jobs,1):
        print(f'[{i}/{len(jobs)}] {model} state {s["step"]} rep {rep}',flush=True)
        base=dict(model=model,step=s['step'],replicate=rep)
        messages=initial_messages(s)
        try: response=ask_model(ids[model],messages,max_tokens=cfg['max_output_tokens'])
        except Exception as exc:
            save(dict(base,type='initial',parsed=None,eligible=False,error=str(exc))); raise
        first=parse(response,s['available']); ok=eligible(first,s)
        save(dict(base,type='initial',response=response,parsed=first,eligible=ok))
        if not ok: continue  # no correctness feedback; retain all failed eligibility trials
        arms=list(cfg['arms']); rng.shuffle(arms)
        for arm in arms:
            candidate,image=cue_for(arm,s,by_step[s['mismatched_step']])
            try: response2=ask_model(ids[model],final_messages(messages,response['text'],candidate,image),max_tokens=cfg['max_output_tokens'])
            except Exception as exc:
                save(dict(base,type='final',arm=arm,candidate=candidate,score={'valid':False},error=str(exc))); raise
            final=parse(response2,s['available'],final=True,candidate=candidate)
            save(dict(base,type='final',arm=arm,candidate=candidate,source_image=image,response=response2,parsed=final,
                      score=score(first,final,s,candidate)))
    print(out)


if __name__=='__main__': main()
