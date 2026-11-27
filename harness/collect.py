"""Collect every finished trial under results/jobs into one table.

Writes results/runs.csv and results/runs.jsonl, one row per trial:
  job, trial, task, agent, model, overall, milestones_passed, m0..m5,
  wall_time_s, agent_time_s, tokens (input incl. cache / cache / output),
  cost_usd, cost_capped, timed_out, exception, and paths to the trajectory,
  final diff, and grade details.

Usage: python harness/collect.py [--jobs results/jobs]
"""

import argparse
import csv
import datetime
import re
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_LABELS = {'claude-code': 'Claude Code', 'codex': 'Codex',
                'terminus-2': 'Gemini (Terminus 2)'}


EPOCH = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)


def ts(s):
    """ISO timestamp, or elapsed time from the run's start ("+12m30.5s", as in
    the published copy, where absolute times were removed)."""
    if not s:
        return None
    m = re.fullmatch(r'([+-])(?:(\d+)h)?(\d+)m([\d.]+)s', s)
    if m:
        sec = int(m.group(2) or 0) * 3600 + int(m.group(3)) * 60 + float(m.group(4))
        return EPOCH + datetime.timedelta(seconds=-sec if m.group(1) == '-' else sec)
    return datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))


def seconds(a, b):
    return round((ts(b) - ts(a)).total_seconds(), 1) if a and b else None


def row_for(trial):
    r = json.loads((trial / 'result.json').read_text())
    agent = r.get('agent_result') or {}
    cfg_agent = (r.get('config') or {}).get('agent') or {}
    exc = r.get('exception_info') or {}
    reward_file = trial / 'verifier' / 'reward.json'
    rewards = (json.loads(reward_file.read_text()) if reward_file.exists()
               else (r.get('verifier_result') or {}).get('rewards') or {})
    cap = trial / 'cost_cap.json'
    exc_type = exc.get('exception_type') if isinstance(exc, dict) else None
    row = {
        'job': trial.parent.name,
        'trial': trial.name,
        'task': r.get('task_name'),
        'agent': cfg_agent.get('name'),
        'agent_label': AGENT_LABELS.get(cfg_agent.get('name'), cfg_agent.get('name')),
        'reasoning_effort': (cfg_agent.get('kwargs') or {}).get('reasoning_effort'),
        'model': cfg_agent.get('model_name'),
        'overall': rewards.get('overall', rewards.get('reward')),
        'milestones_passed': rewards.get('milestones_passed'),
        'wall_time_s': seconds(r.get('started_at'), r.get('finished_at')),
        'agent_time_s': seconds((r.get('agent_execution') or {}).get('started_at'),
                                (r.get('agent_execution') or {}).get('finished_at')),
        'input_tokens': agent.get('n_input_tokens'),
        'cache_tokens': agent.get('n_cache_tokens'),
        'output_tokens': agent.get('n_output_tokens'),
        'cost_usd': agent.get('cost_usd'),
        'cost_capped': cap.exists(),
        'timed_out': exc_type == 'AgentTimeoutError',
        'exception': exc_type,
        'trajectory': str(trial / 'agent' / 'trajectory.json'),
        'final_diff': str(trial / 'verifier' / 'final.diff'),
        'grade_details': str(trial / 'verifier' / 'grade.json'),
    }
    if cap.exists():
        est = json.loads(cap.read_text()).get('estimated_spend_usd')
        if row['cost_usd'] is None:
            row['cost_usd'] = est
    for k, v in rewards.items():
        if k[:1] == 'm' and k[1:2].isdigit():
            row[k] = v
    # Continuously scored (performance) tasks
    # (gate, score, raw_score and every task-specific score component)
    if 'gate' in rewards:
        for k, v in rewards.items():
            if k not in row and k not in ('overall', 'reward'):
                row[k] = v
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', default=str(ROOT / 'results' / 'jobs'))
    args = ap.parse_args()
    rows = []
    for result in sorted(Path(args.jobs).glob('*/*/result.json')):
        try:
            rows.append(row_for(result.parent))
        except Exception as e:  # keep going; report the bad trial
            print(f'skip {result.parent}: {e}')
    out = ROOT / 'results'
    with open(out / 'runs.jsonl', 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')
    keys = []
    for row in rows:
        keys += [k for k in row if k not in keys]
    with open(out / 'runs.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(f'{len(rows)} trials -> {out / "runs.csv"}')


if __name__ == '__main__':
    main()
