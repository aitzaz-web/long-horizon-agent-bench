"""Run the overnight queue of paid agent runs, up to eleven at a time (all of it).

  python harness/run_queue.py [--dry-run] [--min-credit 25]

Before each launch the OpenRouter key's remaining credit is checked (the key
itself is never printed); if it is below --min-credit dollars the queue stops,
so no run is started that the key cannot pay for. Each run is
harness/run.py with the agent preset (reasoning effort high) and job name
<task>__<agent>__run1; a run whose job directory already has a result is
skipped, and so is a run that is in progress (its run.py is running, whether
or not this queue started it); in-progress runs count toward the limit, except
that for a task given with --batch, all its agents may start together even
above the limit (up to --parallel runs started by this queue, all on that task).
A run is started only while Docker's containers use less than --max-mem-gb GB
in total (gradings, which use the most memory, run inside the same budget). After a run fails from a harness or network problem, rerun it by
deleting its job directory and starting the queue again.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'harness'))
from run import env_with_dotenv  # noqa: E402

QUEUE = [
    ('arch-msgarch', 'gemini'),
    ('arch-msgarch-perf', 'gemini'),
    ('tomlkit-perf', 'claude-code'), ('tomlkit-perf', 'codex'), ('tomlkit-perf', 'gemini'),
    ('vol-forecast', 'claude-code'), ('vol-forecast', 'codex'), ('vol-forecast', 'gemini'),
    ('apscheduler-throughput', 'claude-code'), ('apscheduler-throughput', 'codex'),
    ('apscheduler-throughput', 'gemini'),
]
# Second plan (task6, task7): every agent once at medium reasoning effort.
QUEUE_MEDIUM = [(t, a) for t in ('sqlparse-tests', 'mpmath-accuracy')
                for a in ('claude-code', 'codex', 'gemini')]
MAX_PARALLEL = 11


def credit_remaining():
    env, _ = env_with_dotenv()
    key = env.get('OPENROUTER_API_KEY')
    req = urllib.request.Request('https://openrouter.ai/api/v1/key',
                                 headers={'Authorization': 'Bearer ' + key})
    d = json.load(urllib.request.urlopen(req, timeout=20))['data']
    return d.get('limit_remaining')  # None = no limit


RUN_LABEL = 'run1'
EFFORT = 'high'


def job_name(task, agent):
    return f'{task}__{"gemini-terminus2" if agent == "gemini" else agent}__{RUN_LABEL}'


def done(task, agent):
    return any((ROOT / 'results' / 'jobs' / job_name(task, agent)).glob('*/result.json'))


def docker_mem_gb():
    """Total memory used by running containers, in GB."""
    out = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{.MemUsage}}'],
                         capture_output=True, text=True).stdout
    unit = {'B': 1e-9, 'KiB': 2**10 / 1e9, 'MiB': 2**20 / 1e9, 'GiB': 2**30 / 1e9}
    total = 0.0
    for line in out.splitlines():
        used = line.split('/')[0].strip()
        num = used.rstrip('KMGiB')
        total += float(num) * unit[used[len(num):]]
    return total


def in_progress(task, agent):
    """run.py is running for this job (started by this queue or another one)."""
    r = subprocess.run(['pgrep', '-f', f'run.py .*--job-name {job_name(task, agent)}( |$)'],
                       capture_output=True)
    return r.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--min-credit', type=float, default=25.0)
    ap.add_argument('--only-agent', help='run only this agent\'s entries')
    ap.add_argument('--only-task', action='append', help='run only these tasks')
    ap.add_argument('--parallel', type=int, default=MAX_PARALLEL)
    ap.add_argument('--max-mem-gb', type=float, default=5.0)
    ap.add_argument('--medium', action='store_true',
                    help='run the task6/task7 queue at medium effort (job label medium_run1)')
    ap.add_argument('--batch', action='append', help='task whose agents may start together')
    a = ap.parse_args()
    global QUEUE, RUN_LABEL, EFFORT
    if a.medium:
        QUEUE, RUN_LABEL, EFFORT = QUEUE_MEDIUM, 'medium_run1', 'medium'
    pending = [q for q in QUEUE if not done(*q) and not in_progress(*q)
               and (not a.only_agent or q[1] == a.only_agent)
               and (not a.only_task or q[0] in a.only_task)]
    running = []
    while pending or running:
        running = [(q, p) for q, p in running if p.poll() is None]
        busy = [q for q in QUEUE if in_progress(*q)]
        limit = min(a.parallel, MAX_PARALLEL)
        while pending and (len(busy) < limit or (
                pending[0][0] in (a.batch or []) and len(running) < limit
                and all(q[0] == pending[0][0] for q, _ in running))):
            mem = docker_mem_gb()
            if mem > a.max_mem_gb:
                break  # wait for memory to free up
            left = credit_remaining()
            if left is not None and left < a.min_credit:
                print(f'STOP: key has ${left:.2f} left (< ${a.min_credit}); '
                      f'not started: {pending}', flush=True)
                pending = []
                break
            task, agent = pending.pop(0)
            busy.append((task, agent))
            cmd = [sys.executable, str(ROOT / 'harness' / 'run.py'), '--task',
                   str(ROOT / 'tasks' / task), '--agent', agent,
                   '--job-name', job_name(task, agent), '--effort', EFFORT]
            print('launch:', ' '.join(cmd), f'(credit left: {left}, docker mem {mem:.1f} GB)',
                  flush=True)
            if a.dry_run:
                continue
            log = open(ROOT / 'results' / 'work' / f'run_{job_name(task, agent)}.log', 'w')
            running.append(((task, agent), subprocess.Popen(cmd, stdout=log,
                                                             stderr=subprocess.STDOUT)))
        if a.dry_run:
            break
        time.sleep(30)
    print('queue finished', flush=True)


if __name__ == '__main__':
    main()
