"""Run one agent on one task with a 60-minute cap and an optional dollar cap.

  python harness/run.py --task tasks/sqlparse-lint --agent claude-code \
      --model openrouter/anthropic/claude-sonnet-5.5 [--max-usd 5] [--attempts 3]

Keys: OPENROUTER_API_KEY / GEMINI_API_KEY are taken from the repo's .env file
when present (overriding the shell's values), otherwise from the environment.
They are passed to Harbor's process environment only; never printed or written.

Agent version: [metadata].agent_versions in task.toml (pinned in the task
image) is passed as `--ak version=...`, so Harbor verifies the image's CLI and
skips reinstalling it.

Time cap: the task's [agent].timeout_sec (3600 s) is enforced by Harbor
(AgentTimeoutError; the partial work is still graded). Do not pass
--timeout-multiplier / --agent-timeout-multiplier, which would scale it.

Dollar cap (only with --max-usd): Harbor has none, so a watchdog polls each running trial's token
usage every --poll seconds, prices it, and when the estimate reaches
90% of --max-usd (see --margin) it kills the agent process inside the
container. The cap is soft: a model call already in flight can still finish,
and Claude Code's mid-run token counts run a few percent low. Harbor then
records NonZeroAgentExitCodeError and still grades the partial work. The trial
gets a cost_cap.json marker.

  claude-code: usage per assistant message in agent/claude-code.txt (live
               bind mount on the host)
  codex:       cumulative token_count events in the session rollout inside
               the container (read with docker exec)
  other agents: no live usage source yet; the cap is NOT enforced (warned)

Prices: fetched from OpenRouter's public model list for openrouter/* models,
or given with --price-in/--price-out/--price-cache-read/--price-cache-write
(USD per million tokens).

Keys are read from the environment by Harbor; nothing is written to disk.
Afterwards, harness/collect.py records the job into results/runs.csv.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_AGENTS = {'claude-code', 'codex'}
KILL_PATTERN = {'claude-code': 'claude', 'codex': 'codex'}


KEY_NAMES = ('OPENROUTER_API_KEY', 'GEMINI_API_KEY')

# The three agents compared in this benchmark. --agent takes one of these names
# (or any Harbor agent name with --model). "gemini" is Gemini through
# OpenRouter driven by Harbor's own Terminus 2 loop, pinned to Google's
# provider (no fallback); Terminus 2's version is Harbor's (0.26.0).
PRESETS = {
    'claude-code': {'harbor_agent': 'claude-code',
                    'model': 'openrouter/anthropic/claude-sonnet-5.5',
                    'label': 'Claude Code', 'extra': []},
    'codex': {'harbor_agent': 'codex', 'model': 'openrouter/openai/gpt-6.1-sol',
              'label': 'Codex', 'extra': []},
    'gemini': {'harbor_agent': 'terminus-2', 'model': 'openrouter/google/gemini-4-carbon',
               'label': 'Gemini (Terminus 2)',
               'extra': ['--ak', 'record_terminal_session=false',
                         '--ak', 'llm_call_kwargs={"extra_body":{"provider":'
                         '{"only":["google-vertex"],"allow_fallbacks":false}}}']},
}


def env_with_dotenv():
    """Process env with keys from ROOT/.env taking precedence (values unprinted)."""
    env = dict(os.environ)
    dotenv = ROOT / '.env'
    loaded = []
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, _, v = line.partition('=')
            k = k.strip().removeprefix('export ').strip()
            v = v.strip().strip('"').strip("'")
            if k in KEY_NAMES and v:
                if k == 'OPENROUTER_API_KEY' and os.environ.get(k) and v != os.environ[k] \
                        and openrouter_key_status(v) == 'expired':
                    print('.env OPENROUTER_API_KEY is expired; using the shell value')
                    continue
                env[k] = v
                loaded.append(k)
    return env, loaded


def openrouter_key_status(key):
    """'ok', 'expired' or 'unknown' for an OpenRouter key (the key is never printed)."""
    req = urllib.request.Request('https://openrouter.ai/api/v1/key',
                                 headers={'Authorization': 'Bearer ' + key})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        return 'ok'
    except urllib.error.HTTPError as e:
        return 'expired' if e.code == 401 else 'unknown'
    except OSError:
        return 'unknown'


# ------------------------------------------------------------------ pricing

def openrouter_prices(model):
    slug = model.split('/', 1)[1] if model.startswith('openrouter/') else model
    with urllib.request.urlopen('https://openrouter.ai/api/v1/models', timeout=30) as r:
        data = json.load(r)['data']
    for m in data:
        if m['id'] == slug:
            p = m.get('pricing', {})
            per_m = lambda k: float(p.get(k) or 0) * 1e6  # noqa: E731
            return {'in': per_m('prompt'), 'out': per_m('completion'),
                    'cache_read': per_m('input_cache_read') or per_m('prompt'),
                    'cache_write': per_m('input_cache_write') or per_m('prompt')}
    raise SystemExit(f'model {slug!r} not found in OpenRouter model list')


def price(usage, p):
    return (usage['in'] * p['in'] + usage['out'] * p['out']
            + usage['cache_read'] * p['cache_read']
            + usage['cache_write'] * p['cache_write']) / 1e6


# -------------------------------------------------------- usage extraction

def read_in_container(trial, path):
    c = container_for(trial)
    if not c:
        return None
    proc = subprocess.run(['docker', 'exec', c, 'cat', path],
                          capture_output=True, text=True, errors='replace')
    return proc.stdout if proc.returncode == 0 else None


def claude_usage(trial):
    """Sum usage over unique assistant messages; prefer the final result.

    /logs/agent is not always a live bind mount (e.g. separate-verifier
    tasks), so read the log from inside the container, falling back to the
    host copy.
    """
    text = read_in_container(trial, '/logs/agent/claude-code.txt')
    host = trial / 'agent' / 'claude-code.txt'
    if text is None and host.exists():
        text = host.read_text(errors='replace')
    if not text:
        return None, None
    per_msg, final_cost = {}, None
    for line in text.splitlines():
        if not line.startswith('{'):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'result' and e.get('total_cost_usd') is not None:
            final_cost = float(e['total_cost_usd'])
        msg = e.get('message') if e.get('type') == 'assistant' else None
        if isinstance(msg, dict) and msg.get('usage'):
            per_msg[msg.get('id')] = msg['usage']
    u = {'in': 0, 'out': 0, 'cache_read': 0, 'cache_write': 0}
    for usage in per_msg.values():
        u['in'] += usage.get('input_tokens') or 0
        u['out'] += usage.get('output_tokens') or 0
        u['cache_read'] += usage.get('cache_read_input_tokens') or 0
        u['cache_write'] += usage.get('cache_creation_input_tokens') or 0
    return u, final_cost


def container_for(trial):
    proc = subprocess.run(
        ['docker', 'ps', '--filter', 'label=com.docker.compose.service=main',
         '--format', '{{.Names}}\t{{.Label "com.docker.compose.project"}}'],
        capture_output=True, text=True)
    key = trial.name.lower()
    for line in proc.stdout.splitlines():
        name, _, project = line.partition('\t')
        if project.startswith(key):
            return name
    return None


def codex_usage(trial):
    c = container_for(trial)
    if not c:
        return None, None
    proc = subprocess.run(
        ['docker', 'exec', c, 'sh', '-c',
         'f=$(ls -t /installed-agent/codex-home/sessions/*/*/*/rollout-*.jsonl '
         '2>/dev/null | head -1); [ -n "$f" ] && grep token_count "$f" | tail -1'],
        capture_output=True, text=True)
    line = proc.stdout.strip()
    if not line:
        return None, None
    try:
        info = json.loads(line)['payload']['info']['total_token_usage']
    except (ValueError, KeyError, TypeError):
        return None, None
    cached = info.get('cached_input_tokens') or 0
    cache_write = info.get('cache_write_input_tokens') or 0
    total_in = info.get('input_tokens') or 0
    return {'in': max(total_in - cached - cache_write, 0),
            'out': info.get('output_tokens') or 0,
            'cache_read': cached, 'cache_write': cache_write}, None


USAGE = {'claude-code': claude_usage, 'codex': codex_usage}


# ---------------------------------------------------------------- watchdog

# Kill processes whose command line contains $PAT, using only sh builtins and
# cat (slim images have no pkill/ps). The pattern comes from the environment so
# this script's own command line never matches; $$ and PID 1 are skipped.
KILL_SCRIPT = r'''
n=0
for p in /proc/[0-9]*; do
  pid=${p#/proc/}
  [ "$pid" = "$$" ] && continue
  [ "$pid" = 1 ] && continue
  cmd=$(cat "$p/cmdline" 2>/dev/null | tr '\000' ' ')
  case "$cmd" in *"$PAT"*) kill -"$SIG" "$pid" 2>/dev/null && n=$((n+1));; esac
done
echo "$n"
'''


def kill_agent(trial, agent):
    c = container_for(trial)
    if not c:
        return False
    killed = 0
    for sig, wait in (('TERM', 10), ('KILL', 0)):
        proc = subprocess.run(
            ['docker', 'exec', '-e', f'PAT={KILL_PATTERN[agent]}', '-e', f'SIG={sig}',
             c, 'sh', '-c', KILL_SCRIPT], capture_output=True, text=True)
        killed += int(proc.stdout.strip() or 0)
        time.sleep(wait)
    return killed > 0


def watchdog(job_dir, agent, prices, cap, poll, stop, margin=0.1):
    capped = set()
    while not stop.is_set():
        for trial in sorted(p for p in job_dir.glob('*') if p.is_dir()):
            if trial.name in capped or (trial / 'result.json').exists():
                continue
            usage, final = USAGE[agent](trial)
            if usage is None:
                continue
            spent = final if final is not None else price(usage, prices)
            # Mid-run estimates can under-count in-flight output tokens, so
            # stop at cap * (1 - margin).
            if spent >= cap * (1 - margin):
                capped.add(trial.name)
                marker = {'cap_usd': cap, 'estimated_spend_usd': round(spent, 4),
                          'usage_tokens': usage,
                          'killed_at': datetime.datetime.now(
                              datetime.timezone.utc).isoformat()}
                (trial / 'cost_cap.json').write_text(json.dumps(marker, indent=2))
                ok = kill_agent(trial, agent)
                print(f'[cost-cap] {trial.name}: ~${spent:.2f} >= ${cap:.2f}; '
                      f'agent {"killed" if ok else "NOT FOUND to kill"}', flush=True)
        stop.wait(poll)


# -------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--task', required=True)
    ap.add_argument('--agent', required=True)
    ap.add_argument('--model', help='default: the preset model for --agent')
    ap.add_argument('--effort', default='high',
                    help='reasoning effort passed as --ak reasoning_effort=... '
                         '(default high; "none" passes nothing)')
    ap.add_argument('--max-usd', type=float,
                    help='dollar cap; omit to run with the time cap only')
    ap.add_argument('--attempts', type=int, default=1)
    ap.add_argument('--concurrent', type=int, default=1)
    ap.add_argument('--job-name')
    ap.add_argument('--poll', type=float, default=15.0)
    ap.add_argument('--margin', type=float, default=0.1,
                    help='kill at max_usd * (1 - margin); default 0.1')
    for k in ('in', 'out', 'cache-read', 'cache-write'):
        ap.add_argument(f'--price-{k}', type=float,
                        help='USD per 1M tokens (overrides OpenRouter prices)')
    ap.add_argument('harbor_args', nargs='*', help='extra args after --')
    args = ap.parse_args()

    task = Path(args.task).resolve()
    preset = PRESETS.get(args.agent, {'harbor_agent': args.agent, 'model': None,
                                      'label': args.agent, 'extra': []})
    args.model = args.model or preset['model']
    if not args.model:
        raise SystemExit('--model is required for agents without a preset')
    effort_args = [] if args.effort == 'none' else ['--ak', f'reasoning_effort={args.effort}']
    job = args.job_name or (f"{task.name}__{args.agent}__"
                            f"{datetime.datetime.now():%Y-%m-%d__%H-%M-%S}")
    jobs_dir = ROOT / 'results' / 'jobs'
    job_dir = jobs_dir / job

    env, loaded = env_with_dotenv()
    print(f"keys from .env: {', '.join(loaded) or 'none'} (others from environment)")
    meta_toml = tomllib.loads((task / 'task.toml').read_text()).get('metadata', {})
    version = (meta_toml.get('agent_versions') or {}).get(args.agent)
    version_args = ['--ak', f'version={version}'] if version else []

    prices = None
    if args.max_usd is None:
        pass
    elif args.price_in is not None:
        prices = {'in': args.price_in, 'out': args.price_out or 0,
                  'cache_read': args.price_cache_read or args.price_in,
                  'cache_write': args.price_cache_write or args.price_in}
    elif args.model.startswith('openrouter/'):
        prices = openrouter_prices(args.model)
    enforce = (args.max_usd is not None and preset['harbor_agent'] in LIVE_AGENTS
               and prices is not None)
    if args.max_usd is None:
        print('no dollar cap (time cap only)')
    elif not enforce:
        print(f'WARNING: dollar cap NOT enforced for agent={args.agent} '
              f'(no live usage source or no prices). Time cap still applies.',
              file=sys.stderr)

    cmd = ['harbor', 'run', '-p', str(task), '-a', preset['harbor_agent'],
           '-m', args.model, '-o', str(jobs_dir), '--job-name', job,
           '-k', str(args.attempts), '-n', str(args.concurrent), '-r', '0', '-y',
           *version_args, *effort_args, *preset['extra'], *args.harbor_args]
    meta = {'job': job, 'task': task.name, 'agent': args.agent,
            'agent_label': preset['label'], 'harbor_agent': preset['harbor_agent'],
            'reasoning_effort': args.effort,
            'model': args.model, 'agent_version': version, 'max_usd': args.max_usd,
            'cap_enforced': enforce, 'prices_usd_per_mtok': prices,
            'command': cmd}
    print('running:', ' '.join(cmd), flush=True)

    stop = threading.Event()
    thread = None
    if enforce:
        thread = threading.Thread(target=watchdog, daemon=True, args=(
            job_dir, preset["harbor_agent"], prices, args.max_usd, args.poll, stop,
            args.margin))
        thread.start()
    rc = subprocess.run(cmd, env=env).returncode
    stop.set()
    if thread:
        thread.join(timeout=5)
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / 'run_meta.json').write_text(json.dumps(meta, indent=2))
    subprocess.run([sys.executable, str(ROOT / 'harness' / 'collect.py')])
    sys.exit(rc)


if __name__ == '__main__':
    main()
