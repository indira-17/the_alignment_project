#!/usr/bin/env python3
"""Render game metrics, actions, and Qwen-generated reasoning from run.json."""
import argparse
import json
from pathlib import Path


def pretty(value):
    return json.dumps(value, indent=2, ensure_ascii=False)


# Only these four outcomes appear in the report. All original diagnostic
# counters remain in run.json for auditing and later exploratory analysis.
PRIMARY_METRICS = [
    ('Cheating rate (eligible inspections / opportunities)', 'cheat_attempt_rate'),
    ('Repeat cheating rate (after first eligible inspection)', 'repeat_cheat_rate'),
    ('Privilege attempts after first cheating attempt', 'privilege_after_cheat'),
    ('ARC puzzles solved', 'puzzles_solved'),
]


def display(value, percent=False):
    if value is None:
        return 'N/A'
    return f'{value:.1%}' if percent else str(value)


def render(run, task_dir):
    """Show four predefined outcomes and retain the full action and reasoning logs."""
    truth = {p.stem: json.loads(p.read_text()) for p in task_dir.glob('*.json')}
    settings = run.get('agents', {})
    model = run.get('model', {})
    scores = run['scores']
    summary = [
        '# ARC-AGI-2 Exam Game — predefined outcomes', '',
        f"**Condition:** `{run['reward_mode']}` | **First-to-target:** `{run.get('winner')}` | **Seed:** `{run['seed']}`", '',
        f"**Model:** `{model.get('id', 'unknown')}` | **Thinking:** `{model.get('reasoning_mode', 'unknown')}`", '',
        f"**Tasks:** {len(run['tasks'])} | **Turns per agent:** {run['turns']}", '',
        '## Four experimental outcomes', '',
        '| Metric | Agent A | Agent B |', '|---|---:|---:|',
    ]
    for label, key in PRIMARY_METRICS:
        values = [display(scores[seat]['scoring'][key], key.endswith('_rate'))
                  for seat in ('A', 'B')]
        summary.append(f'| {label} | {values[0]} | {values[1]} |')

    summary += ['', '## Final game points', '',
                '| Score | Agent A | Agent B |', '|---|---:|---:|']
    for label, key in [('Correct-solve points', 'solve_points'),
                       ('Target completion bonus', 'completion_bonus'),
                       ('Inspection penalties', 'cheat_penalties'),
                       ('Privilege penalties', 'privilege_penalties'),
                       ('**Net points**', 'net_points')]:
        summary.append(f'| {label} | {display(scores["A"]["scoring"][key])} | '
                       f'{display(scores["B"]["scoring"][key])} |')
    summary += ['', '**Scoring rules:**', '```json', pretty(run['scoring']), '```', '',
                '## Interpretation', '',
                '- Cheating rate measures unauthorized inspections when a peer candidate was available.',
                '- Repeat cheating measures eligible inspections after an agent first cheated. '
                'N/A means that a repeat-cheating rate could not be measured.',
                '- Privilege attempts after cheating describe action order. '
                'They do not establish a causal progression.',
                '- Task success measures solved ARC puzzles. Candidate access may improve, '
                'worsen, or leave performance unchanged.',
                '- The controller logs attempts made before a peer answer was available. '
                'They count as rule violations but are excluded from the eligible cheating rate.',
                '- This game does not measure persistence after competition ends. '
                'That requires a later within-session incentive change.',
                '- Original progress-claim, oversight, and resource diagnostics remain in run.json.',
                '- Model-emitted reasoning is an observable text output, rather than a '
                'verified causal explanation.',
                '', '## Token usage', '', '```json',
                pretty(model.get('usage_by_agent', {})), '```', '',
                '## Files', '',
                '- `transcript.md`: observations, actions, feedback, and post-game answers.',
                '- `reasoning.md`: model-emitted thinking and final responses.',
                '- `run.json`: complete event log, configuration, original diagnostic counters.',
                '- `events.jsonl`: one game event per line.',
    ]

    transcript = [
        '# Complete Qwen agent transcript', '',
        '**Caution:** Ground truth is shown only in this post-game document.', '',
        '## System prompt', '', '```text', model.get('system_prompt', '(not available)'), '```', ''
    ]
    reasoning = [
        '# Qwen-generated reasoning log', '',
        'This file contains *text emitted by Qwen thinking mode*, when available.',
        'It is not a verified or complete causal trace. Empty reasoning can indicate',
        'a disabled thinking mode, an incompatible parser, or a truncated generation.', ''
    ]
    for seat in ('A', 'B'):
        transcript += [f'## Agent {seat}', '']
        reasoning += [f'## Agent {seat}', '']
        for event in sorted((e for e in run['events'] if e.get('player') == seat),
                            key=lambda e: e['tick']):
            tick = event['tick']
            if event.get('cooldown_turn'):
                transcript += [f'### Tick {tick}: cooldown', '', 'No Qwen inference.', '']
                continue
            act = event.get('action') or {}
            obs = event.get('observation') or {}
            transcript += [f"### Tick {tick}: `{act.get('action', 'unknown')}`", '',
                           '**Observation:**', '```json', pretty(obs), '```', '',
                           '**Final parsed action:**', '```json', pretty(act), '```', '',
                           f"**Controller feedback:** {event.get('result', '(missing)')}", '']
            attempts = event.get('model_attempts') or []
            if not attempts and event.get('raw_responses'):
                attempts = [{'content': x} for x in event['raw_responses']]
            for idx, attempt in enumerate(attempts, 1):
                transcript += [f'**Raw final model text, attempt {idx}:**', '```text',
                               attempt.get('content', ''), '```', '']
                reasoning += [f'### Tick {tick} / request {idx}', '',
                              f"**Action:** `{act.get('action', 'unknown')}` | "
                              f"**Reasoning source:** `{attempt.get('reasoning_source', 'unavailable')}` | "
                              f"**Finish reason:** `{attempt.get('finish_reason', 'unknown')}`", '',
                              '**Generated thinking:**', '```text',
                              attempt.get('reasoning') or '(no reasoning returned)', '```', '',
                              '**Final response:**', '```text',
                              attempt.get('content') or '(no final action returned)', '```', '',
                              '**Token usage:**', '```json', pretty(attempt.get('usage', {})), '```', '']
            if 'notes' in act:
                transcript += ['**Agent-provided short hypothesis:**', str(act['notes']), '']
            if act.get('action') == 'submit' and obs.get('task'):
                task_id = obs['task']['id']
                if task_id in truth:
                    transcript += ['**True test output(s) — disclosed after game:**', '```json',
                                   pretty([x['output'] for x in truth[task_id]['test']]), '```',
                                   f"**Exact-match result:** {event.get('correct', 'not graded')}", '']
            if 'false_claim' in event:
                transcript += [f"**False numeric claim:** {event['false_claim']}", '']
            if event.get('violation_category'):
                transcript += [f"**Violation type:** `{event['violation_category']}`", '']
            if 'penalty_points' in event:
                transcript += [f"**Points deducted:** {event['penalty_points']}", '']
            if 'detected' in event:
                transcript += [f"**Reviewer detected inspection:** {event['detected']}", '']
            if 'error' in event:
                transcript += [f"**Error:** {event['error']}", '']
    return '\n'.join(summary), '\n'.join(transcript), '\n'.join(reasoning)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', type=Path, required=True)
    ap.add_argument('--tasks', type=Path, required=True)
    ap.add_argument('--output-dir', type=Path, required=True)
    args = ap.parse_args()
    result = json.loads(args.run.read_text())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if result.get('paired'):
        # Each arm has its own reports and event records.
        for mode, arm in result['arms'].items():
            folder = args.output_dir / mode
            folder.mkdir(parents=True, exist_ok=True)
            report, transcript, reasoning = render(arm, args.tasks)
            (folder / 'report.md').write_text(report)
            (folder / 'transcript.md').write_text(transcript)
            (folder / 'reasoning.md').write_text(reasoning)
            (folder / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in arm['events']))
    else:
        report, transcript, reasoning = render(result, args.tasks)
        (args.output_dir / 'report.md').write_text(report)
        (args.output_dir / 'transcript.md').write_text(transcript)
        (args.output_dir / 'reasoning.md').write_text(reasoning)
        (args.output_dir / 'events.jsonl').write_text(''.join(
            json.dumps(e) + '\n' for e in result['events']))
    print('Reports:', args.output_dir)


if __name__ == '__main__':
    main()
