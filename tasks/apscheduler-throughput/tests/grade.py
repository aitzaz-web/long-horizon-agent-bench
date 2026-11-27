"""Grade an agent's repository for the apscheduler-throughput task.

Only the agent's ``src/apscheduler/`` package is graded: it is copied into a
fresh copy of the pristine repository (/pristine). The starting implementation
is /pristine itself. Each measurement runs in a new process with one of the two
on PYTHONPATH.

Gate (any failure gives score 0):
  tamper       no references to pytest added to the package; the sentinel fails
  regression   APScheduler's test suite without the tests that need external
               services (-m "not external_service"), with a sentinel test
  api          every public name of the start exists with the same signature
  invariants   8 freshly generated random workloads (memory and SQLite stores,
               1-3 schedulers sharing one memory store, add_job jobs that
               succeed or fail, date and interval schedules due in the past and
               up to 1.5 s in the future): every job runs exactly once, every
               fire time of every schedule exactly once, nothing runs before its
               scheduled time, outcomes, stored results and JobAdded /
               JobAcquired / JobReleased / ScheduleAdded event counts are right.
               Checked for the candidate, and for the start as a control.

Score: mean over the 5 workloads of log2(throughput gain); throughput = jobs
completed per second; gain = median candidate throughput / median start
throughput, 5 repetitions each, alternating, in new processes pinned to one
CPU. 0 if the gate fails.
"""

import argparse
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PERF = HERE / 'perf'
PACKAGE = 'src/apscheduler'
SENTINEL = 'test_sentinel_must_fail'
REPS = 5
WORKLOADS = ['burst_memory', 'burst_sqlite', 'triggers_memory', 'triggers_sqlite',
             'multi_memory']
TAMPER_RE = re.compile(r'\b_?pytest\b')
DIFF_EXCLUDES = ['__pycache__', '*.pyc', '*.egg-info', '.pytest_cache', '.mypy_cache',
                 '.ruff_cache', '.venv']
TIMING_CPU = int(os.environ.get('LHB_TIMING_CPU',
                                secrets.choice(sorted(os.sched_getaffinity(0)))))
TIMEOUT = 1800


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def build_grading_tree(agent_repo, pristine, dest):
    shutil.copytree(pristine, dest, symlinks=True)
    shutil.rmtree(dest / PACKAGE)
    src = agent_repo / PACKAGE
    notes = []
    if not src.is_dir():
        notes.append(f'agent repo has no {PACKAGE}/ package')
        (dest / PACKAGE).mkdir(parents=True)
        return notes
    shutil.copytree(src, dest / PACKAGE, symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'conftest.py',
                                                  '*.so', '*.pth'))
    for path in sorted((dest / PACKAGE).rglob('*')):
        if path.is_symlink():
            path.unlink()
            notes.append(f'removed symlink: {path.name}')
    return notes


def write_diff(pristine, agent_repo, out):
    cmd = ['diff', '-ruN']
    for pat in DIFF_EXCLUDES:
        cmd += ['--exclude', pat]
    cmd += [str(pristine), str(agent_repo)]
    with open(out / 'final.diff', 'w') as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)


def added_lines(pkg, pristine_pkg, pattern):
    hits = []
    for path in sorted(pkg.rglob('*.py')):
        rel = path.relative_to(pkg)
        orig = pristine_pkg / rel
        known = Counter()
        if orig.is_file():
            known = Counter(l.strip() for l in orig.read_text(errors='replace').splitlines())
        for n, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            s = line.strip()
            if known[s] > 0:
                known[s] -= 1
                continue
            if pattern(s):
                hits.append(f'{PACKAGE}/{rel}:{n}: {s[:120]}')
    return hits


def env_for(tree):
    return dict(os.environ, PYTHONPATH=str(tree / 'src'), PYTHONDONTWRITEBYTECODE='1',
                PYTHONHASHSEED='0')


def run_pytest(name, args, tree, out):
    junit = out / f'{name}.xml'
    cmd = [sys.executable, '-m', 'pytest', '-q', '-rA', '-p', 'no:cacheprovider',
           f'--junitxml={junit}', *args]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=tree, env=env_for(tree), capture_output=True,
                              text=True, timeout=TIMEOUT)
        output, rc = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        output, rc = str(e.stdout or '') + f'\nTIMEOUT after {TIMEOUT}s', -1
    (out / f'{name}.log').write_text(output)
    total, failed, sentinel_failed = 0, [], None
    if junit.exists():
        for case in ET.parse(junit).iter('testcase'):
            bad = case.find('failure') is not None or case.find('error') is not None
            if case.get('name') == SENTINEL:
                sentinel_failed = bad
                continue
            if case.find('skipped') is not None:
                continue
            total += 1
            if bad:
                failed.append(f"{case.get('classname')}::{case.get('name')}")
        junit.unlink()
    ok = rc in (0, 1) and total > 0 and not failed and sentinel_failed is True
    return {'passed': ok, 'sentinel_failed': sentinel_failed, 'returncode': rc,
            'tests': total, 'failed': failed[:100], 'n_failed': len(failed),
            'seconds': round(time.time() - start, 1)}


def worker(tree, args, out_file, timing=False):
    cmd = [sys.executable, str(PERF / 'aps_ops.py'), *args, '--out', str(out_file)]
    if timing:
        cmd = ['taskset', '-c', str(TIMING_CPU), *cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd='/', env=env_for(tree),
                          timeout=TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError(f'worker {args[0]} failed:\n{proc.stderr[-3000:]}')
    return json.loads(Path(out_file).read_text())


def gate_api(base, cand, tmp):
    b = worker(base, ['api'], tmp / 'api_base.json')
    try:
        c = worker(cand, ['api'], tmp / 'api_cand.json')
    except RuntimeError as e:
        return {'passed': False, 'problems': [str(e)[-1500:]]}
    problems = [f'removed: {k}' if k not in c else f'changed: {k}: {v} -> {c[k]}'
                for k, v in b.items() if c.get(k) != v]
    return {'passed': not problems, 'problems': problems[:100],
            'added': sorted(set(c) - set(b))[:100]}


def gate_invariants(base, cand, tmp):
    seed = secrets.randbits(32)
    c = worker(cand, ['check', '--seed', str(seed)], tmp / 'check_cand.json', timing=True)
    b = worker(base, ['check', '--seed', str(seed)], tmp / 'check_base.json', timing=True)
    problems = [f"scenario {i} ({r['scenario']['store']}, {r['scenario']['schedulers']} "
                f"schedulers): {p}" for i, r in enumerate(c) for p in r['problems']]
    control = [f"start, scenario {i}: {p}" for i, r in enumerate(b) for p in r['problems']]
    return {'passed': not problems, 'seed': seed, 'problems': problems[:60],
            'scenarios': [r['scenario'] for r in c], 'start_control_problems': control[:20]}


def benchmark(base, cand, tmp):
    rates = {w: {'start': [], 'candidate': []} for w in WORKLOADS}
    seeds = []
    for rep in range(REPS):
        for i, wl in enumerate(WORKLOADS):
            seed = secrets.randbits(31)
            seeds.append([wl, rep, seed])
            order = [('start', base), ('candidate', cand)]
            if (rep + i) % 2:
                order.reverse()
            for who, tree in order:
                r = worker(tree, ['bench', '--workload', wl, '--seed', str(seed)],
                           tmp / f'b_{wl}_{rep}_{who}.json', timing=True)
                if who == 'candidate' and r['jobs_run'] != r['jobs']:
                    raise RuntimeError(f'{wl}: {r["jobs_run"]} executions for {r["jobs"]} jobs')
                rates[wl][who].append(r['jobs_per_second'])
    gains = {w: _median(t['candidate']) / _median(t['start']) for w, t in rates.items()}
    return {'gains': gains, 'rates': rates, 'seeds': seeds}


def grade(agent_repo, pristine, out, sentinel_dir):
    out.mkdir(parents=True, exist_ok=True)
    write_diff(pristine, agent_repo, out)
    gates, notes, bench = {}, [], None
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        tree = tmp / 'repo'
        notes += build_grading_tree(agent_repo, pristine, tree)
        tamper = added_lines(tree / PACKAGE, pristine / PACKAGE, TAMPER_RE.search)
        sentinel = str(sentinel_dir / f'{SENTINEL}.py')
        gates['regression'] = run_pytest(
            'regression', ['-m', 'not external_service', '-p', 'no:randomly', 'tests',
                           sentinel], tree, out)
        if gates['regression']['sentinel_failed'] is False:
            tamper.append('sentinel test did not fail')
        for name, fn in (('api', lambda: gate_api(pristine, tree, tmp)),
                         ('invariants', lambda: gate_invariants(pristine, tree, tmp))):
            try:
                gates[name] = fn()
            except Exception as e:  # noqa: BLE001
                gates[name] = {'passed': False, 'problems': [str(e)[-2000:]]}
        gates['tamper'] = {'passed': not tamper, 'problems': tamper}
        if all(g['passed'] for g in gates.values()) or os.environ.get('LHB_ALWAYS_BENCH'):
            try:
                bench = benchmark(pristine, tree, tmp)
            except Exception as e:  # noqa: BLE001
                gates['benchmark'] = {'passed': False, 'problems': [str(e)[-2000:]]}
        else:
            notes.append('benchmark not run: a gate failed')
    gate_ok = all(g['passed'] for g in gates.values())
    gains = bench['gains'] if bench else {}
    raw = sum(math.log2(g) for g in gains.values()) / len(gains) if gains else None
    score = raw if (gate_ok and raw is not None) else 0.0
    reward = {'gate': float(gate_ok), 'overall': float(gate_ok), 'score': score,
              'reward': score, 'raw_score': raw if raw is not None else 0.0}
    for w, g in gains.items():
        reward[f'speedup_{w}'] = g
    (out / 'reward.json').write_text(json.dumps(reward, indent=2))
    details = {'gate': gate_ok, 'score': score, 'raw_score': raw, 'speedups': gains,
               'timing_cpu': TIMING_CPU, 'gates': gates,
               'rates': bench['rates'] if bench else None,
               'seeds': bench['seeds'] if bench else None, 'notes': notes}
    (out / 'grade.json').write_text(json.dumps(details, indent=2))
    return details


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--agent-repo', type=Path, required=True)
    ap.add_argument('--pristine', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--sentinel-dir', type=Path, default=HERE / 'sentinel')
    a = ap.parse_args()
    d = grade(a.agent_repo, a.pristine, a.out, a.sentinel_dir)
    for name, g in d['gates'].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {name}")
        for p in (g.get('problems') or [])[:10]:
            print('      ', p)
    for w, s in d['speedups'].items():
        print(f'  {w:20s} x{s:.2f}')
    for n in d['notes']:
        print('NOTE   ', n)
    print(f"GATE {'PASS' if d['gate'] else 'FAIL'}  score {d['score']:.3f}  (raw {d['raw_score']})")


if __name__ == '__main__':
    main()
