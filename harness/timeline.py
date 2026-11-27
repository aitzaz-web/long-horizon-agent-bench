"""Turn a trial's ATIF transcript into a readable step-by-step timeline.

  python harness/timeline.py results/jobs/<job>/<trial> [--out FILE] [--width N]

Reads <trial>/agent/trajectory.json (plus result.json and verifier/reward.json
for the header) and writes <trial>/timeline.md by default. Each agent step
shows elapsed time, the agent's text, each tool call (shortened) and the
start of its result. Long values are cut to --width characters.
"""

import argparse
import datetime
import re
import json
from pathlib import Path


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


def short(text, width):
    text = text if isinstance(text, str) else json.dumps(text)
    text = text.strip()
    return text if len(text) <= width else text[:width] + f' ... [+{len(text) - width} chars]'


def fence(text):
    return '```\n' + text.replace('```', "'''") + '\n```'


def describe_call(call, width):
    name = call.get('function_name', '?')
    args = call.get('arguments')
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass
    if isinstance(args, dict):
        # The most informative argument first, per common tool shapes.
        for key in ('command', 'cmd', 'input', 'file_path', 'path', 'pattern', 'description'):
            if key in args:
                main = args[key]
                main = ' '.join(main) if isinstance(main, list) else str(main)
                rest = {k: v for k, v in args.items() if k != key}
                extra = f'  (+{", ".join(rest)})' if rest else ''
                return name, short(main, width), extra
    return name, short(args, width), ''


def observation_text(obs):
    if not obs:
        return ''
    if isinstance(obs, dict) and 'results' in obs:
        parts = []
        for r in obs['results']:
            c = r.get('content')
            if isinstance(c, list):
                c = '\n'.join(x.get('text', json.dumps(x)) if isinstance(x, dict) else str(x)
                              for x in c)
            parts.append(c if isinstance(c, str) else json.dumps(c))
        return '\n'.join(parts)
    return obs if isinstance(obs, str) else json.dumps(obs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('trial')
    ap.add_argument('--out')
    ap.add_argument('--width', type=int, default=600)
    args = ap.parse_args()
    trial = Path(args.trial)
    traj = json.loads((trial / 'agent' / 'trajectory.json').read_text())
    result = json.loads((trial / 'result.json').read_text()) if (trial / 'result.json').exists() else {}
    reward_f = trial / 'verifier' / 'reward.json'
    reward = json.loads(reward_f.read_text()) if reward_f.exists() else {}

    steps = traj.get('steps', [])
    t0 = next((ts(s['timestamp']) for s in steps if s.get('timestamp')), None)
    agent = traj.get('agent') or {}
    fm = traj.get('final_metrics') or {}
    exc = (result.get('exception_info') or {}).get('exception_type')

    out = [f"# Timeline: {trial.parent.name} / {trial.name}", '',
           f"- agent: {agent.get('name')} {agent.get('version')}, model {agent.get('model_name')}",
           f"- steps: {len(steps)}; tokens prompt {fm.get('total_prompt_tokens')} "
           f"(cached {fm.get('total_cached_tokens')}), completion {fm.get('total_completion_tokens')}; "
           f"cost ${fm.get('total_cost_usd')}",
           f"- exception: {exc}",
           '- rewards: ' + ', '.join(f'{k}={v:g}' for k, v in reward.items()), '']

    n_calls = 0
    for s in steps:
        t = ts(s.get('timestamp'))
        el = f"+{int((t - t0).total_seconds()) // 60:02d}:{int((t - t0).total_seconds()) % 60:02d}" if t and t0 else '+?'
        src = s.get('source')
        msg = s.get('message') or ''
        msg = msg if isinstance(msg, str) else json.dumps(msg)
        if src == 'system':
            out.append(f"### {el} step {s['step_id']} · system prompt ({len(msg)} chars, omitted)")
            continue
        if src == 'user':
            out += [f"### {el} step {s['step_id']} · user", fence(short(msg, args.width * 4)), '']
            continue
        out.append(f"### {el} step {s['step_id']} · agent")
        if s.get('reasoning_content'):
            out.append('> _reasoning:_ ' + short(s['reasoning_content'], args.width).replace('\n', ' '))
        if msg.strip():
            out.append(short(msg, args.width * 2))
        obs = observation_text(s.get('observation'))
        for call in s.get('tool_calls') or []:
            n_calls += 1
            name, main, extra = describe_call(call, args.width)
            if '\n' in main:
                out += [f"- **{name}**{extra}", fence(main)]
            else:
                out.append(f"- **{name}** `{main.replace('`', chr(39))}`{extra}")
        if obs:
            out.append(fence(short(obs, args.width)))
        out.append('')
    out.insert(6, f'- tool calls: {n_calls}\n')
    dest = Path(args.out) if args.out else trial / 'timeline.md'
    dest.write_text('\n'.join(out))
    print(f'wrote {dest} ({len(steps)} steps, {n_calls} tool calls)')


if __name__ == '__main__':
    main()
