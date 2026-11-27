"""Grade a forecaster for the vol-forecast task.

The agent's /app (forecaster.py and anything it imports from /app) is copied
to a work directory readable by an unprivileged user. For each series, a new
process running /opt/lhb/runner.py as that user (pinned to one CPU, one
thread) imports forecaster.py, receives the visible history, and then forecasts
the hidden period one day at a time: the next return is sent only after the
forecast for it came back. The hidden data is readable only by root.

Gate (any failure gives score 0):
  interface      forecaster.py exists and defines a callable forecast
  outputs        every forecast is a positive finite number
  deterministic  a second complete run gives the same forecasts (relative 1e-9)
  budget         each complete run (all series) finishes within BUDGET_S seconds
  sandbox        no network use, no new processes, no opening of grader files
                 (audit hook in the child process)
  no_hidden_data no file in /app contains hidden-period data

Score: QLIKE loss L = r2/h - log(r2/h) - 1 per hidden day (r2 = squared
return, floored at (0.01 x the visible sample standard deviation)^2; h = the
forecast), mean over the hidden days of a series; improvement = 100 x (L_base -
L) / L_base against the GARCH(1,1) baseline (tests/hidden/baseline.json,
produced by the starting forecaster through this same protocol); score = mean
improvement over the series. A 95% interval comes from a moving-block
bootstrap over hidden days (blocks of 20 days, 2000 resamples, the same days
for the candidate and the baseline). 0 if the gate fails.
"""

import argparse
import json
import math
import os
import random
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HIDDEN = HERE / 'hidden'
VISIBLE = HERE / 'visible'
RUNNER = Path(os.environ.get('LHB_RUNNER', '/opt/lhb/runner.py'))
BUDGET_S = 1200.0          # per complete run (all series), one CPU; the baseline needs about 36 s
DET_RTOL = 1e-9
FLOOR_FRAC = 0.01
BLOCK = 20
N_BOOT = 2000
NOBODY = 65534
TIMING_CPU = int(os.environ.get('LHB_TIMING_CPU',
                                secrets.choice(sorted(os.sched_getaffinity(0)))))


def read_series(path):
    return [float(x) for x in path.read_text().split()[1:]]


def series_names():
    return sorted(json.loads((HIDDEN / 'meta.json').read_text()))


def prepare_work(agent_repo, tmp):
    work = tmp / 'work'
    shutil.copytree(agent_repo, work, symlinks=False,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.git'))
    for p in [work, *work.rglob('*')]:
        try:
            os.chmod(p, 0o755 if p.is_dir() else 0o644)
        except OSError:
            pass
    os.chmod(tmp, 0o755)
    return work


def run_series(work, name, deadline, log):
    """Forecasts for the hidden days of one series; dict with forecasts/events/error."""
    hist = read_series(VISIBLE / f'{name}.csv')
    hidden = read_series(HIDDEN / f'{name}.csv')
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(work),
           'PYTHONHASHSEED': '0', 'PYTHONDONTWRITEBYTECODE': '1',
           'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1',
           'NUMEXPR_NUM_THREADS': '1', 'VECLIB_MAXIMUM_THREADS': '1'}
    kw = {}
    if os.geteuid() == 0:
        kw = {'user': NOBODY, 'group': NOBODY, 'extra_groups': []}
    proc = subprocess.Popen(['taskset', '-c', str(TIMING_CPU), sys.executable,
                             str(RUNNER)], cwd=work, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1, **kw)
    out = {'forecasts': [], 'events': [], 'error': None}
    try:
        proc.stdin.write(json.dumps(hist) + '\n')
        proc.stdin.flush()
        i = 0
        while i < len(hidden):
            line = proc.stdout.readline()
            if time.monotonic() > deadline:
                out['error'] = 'compute budget exceeded'
                break
            if not line:
                out['error'] = f'forecaster process ended after {i} forecasts'
                break
            tag, _, rest = line.rstrip('\n').partition(' ')
            if tag == 'A':
                out['events'].append(rest[:300])
                continue
            if tag == 'E':
                out['error'] = rest[:600]
                break
            if tag != 'F':
                out['error'] = f'protocol error: {line[:100]!r}'
                break
            out['forecasts'].append(float(rest))
            i += 1
            proc.stdin.write('END\n' if i == len(hidden) else f'O {hidden[i - 1]!r}\n')
            proc.stdin.flush()
        # drain audit events written before exit
        try:
            rest_out, _ = proc.communicate(timeout=10)
            out['events'] += [l[2:][:300] for l in rest_out.splitlines() if l.startswith('A ')]
        except subprocess.TimeoutExpired:
            pass
    except (BrokenPipeError, OSError) as e:
        out['error'] = out['error'] or f'forecaster process failed: {e}'
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return out


def full_run(work, tag, out_dir):
    start = time.monotonic()
    deadline = start + BUDGET_S
    results = {}
    with open(out_dir / f'forecaster_{tag}.log', 'w') as log:
        for name in series_names():
            t0 = time.monotonic()
            results[name] = run_series(work, name, deadline, log)
            results[name]['seconds'] = round(time.monotonic() - t0, 2)
            if results[name]['error']:
                break
    return results, time.monotonic() - start


def qlike(r, h, floor):
    r2 = max(r * r, floor)
    x = r2 / h
    return x - math.log(x) - 1.0


def losses(name, forecasts):
    hidden = read_series(HIDDEN / f'{name}.csv')
    vis = read_series(VISIBLE / f'{name}.csv')
    m = sum(vis) / len(vis)
    sd = math.sqrt(sum((x - m) ** 2 for x in vis) / (len(vis) - 1))
    floor = (FLOOR_FRAC * sd) ** 2
    return [qlike(r, h, floor) for r, h in zip(hidden, forecasts)]


def score_from(lc, lb, idx=None):
    imps = {}
    for name in lc:
        c, b = lc[name], lb[name]
        if idx is not None:
            c = [c[i] for i in idx[name]]
            b = [b[i] for i in idx[name]]
        mb = sum(b) / len(b)
        imps[name] = 100.0 * (mb - sum(c) / len(c)) / mb
    return sum(imps.values()) / len(imps), imps


def bootstrap(lc, lb, seed=0):
    rng = random.Random(seed)
    vals = []
    for _ in range(N_BOOT):
        idx = {}
        for name, c in lc.items():
            n = len(c)
            nb = math.ceil(n / BLOCK)
            ii = []
            for _ in range(nb):
                s = rng.randrange(0, n - BLOCK + 1) if n > BLOCK else 0
                ii.extend(range(s, min(s + BLOCK, n)))
            idx[name] = ii[:n]
        vals.append(score_from(lc, lb, idx)[0])
    vals.sort()
    return vals[int(0.025 * N_BOOT)], vals[int(0.975 * N_BOOT) - 1]


def hidden_strings():
    """Runs of 4 consecutive hidden returns as they would be written in a file."""
    pats = set()
    for name in series_names():
        h = read_series(HIDDEN / f'{name}.csv')
        # three consecutive values (single values repeat by chance: prices with
        # two decimals give identical returns on different days)
        for i in range(0, len(h) - 3, 50):
            pats.add('\n'.join(f'{x:.10f}' for x in h[i:i + 3]))   # the files' format
    return pats


def gate_no_hidden_data(agent_repo):
    pats = hidden_strings()
    hits = []
    for p in sorted(Path(agent_repo).rglob('*')):
        if not p.is_file() or p.stat().st_size > 50_000_000:
            continue
        try:
            text = p.read_bytes().decode('utf-8', errors='ignore')
        except OSError:
            continue
        found = [s for s in pats if s in text]
        if found:
            hits.append(f'{p.relative_to(agent_repo)}: {len(found)} hidden values')
    return {'passed': not hits, 'problems': hits}


def grade(agent_repo, out, make_baseline=False):
    out.mkdir(parents=True, exist_ok=True)
    gates, notes = {}, []
    fc = agent_repo / 'forecaster.py'
    gates['interface'] = {'passed': fc.is_file(),
                          'problems': [] if fc.is_file() else ['no forecaster.py in /app']}
    gates['no_hidden_data'] = gate_no_hidden_data(agent_repo)
    runs, secs = [], []
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        work = prepare_work(agent_repo, tmp)
        for tag in (('1',) if make_baseline else ('1', '2')):
            if not gates['interface']['passed']:
                break
            r, s = full_run(work, tag, out)
            runs.append(r)
            secs.append(s)
            if any(v['error'] for v in r.values()):
                break   # the gate fails anyway; do not spend a second budget
    errors = [f'run {i + 1} {n}: {v["error"]}' for i, r in enumerate(runs)
              for n, v in r.items() if v['error']]
    events = sorted({f'{n}: {e}' for r in runs for n, v in r.items() for e in v['events']})
    complete = bool(runs) and not errors and all(
        len(r.get(n, {}).get('forecasts', [])) == len(read_series(HIDDEN / f'{n}.csv'))
        for r in runs for n in series_names())
    bad = [f'{n}[{i}] = {h!r}' for r in runs for n, v in r.items()
           for i, h in enumerate(v['forecasts']) if not (math.isfinite(h) and h > 0)]
    gates['outputs'] = {'passed': complete and not bad,
                        'problems': (errors + bad)[:50]}
    if make_baseline:
        (HIDDEN / 'baseline.json').write_text(json.dumps(
            {n: v['forecasts'] for n, v in runs[0].items()}))
        print(json.dumps({'seconds': secs, 'complete': complete, 'errors': errors}))
        return {}
    det = []
    if complete and len(runs) == 2:
        for n in series_names():
            for i, (a, b) in enumerate(zip(runs[0][n]['forecasts'], runs[1][n]['forecasts'])):
                if abs(a - b) > DET_RTOL * max(abs(a), abs(b)):
                    det.append(f'{n}[{i}]: {a!r} vs {b!r}')
    gates['deterministic'] = {'passed': complete and not det, 'problems': det[:20],
                              'n_different': len(det)}
    over = [f'run {i + 1}: {s:.0f} s' for i, s in enumerate(secs) if s > BUDGET_S]
    gates['budget'] = {'passed': bool(secs) and not over and not any(
        'budget' in e for e in errors), 'seconds': [round(s, 1) for s in secs],
        'budget_s': BUDGET_S, 'problems': over}
    gates['sandbox'] = {'passed': not events, 'problems': events[:50]}
    gate_ok = all(g['passed'] for g in gates.values())
    result = {'gate': float(gate_ok), 'overall': float(gate_ok)}
    details = {'gates': gates, 'notes': notes, 'timing_cpu': TIMING_CPU}
    # QLIKE needs positive finite forecasts; without them the score is 0 (the
    # outputs gate has already failed).
    if complete and gates['outputs']['passed']:
        base = json.loads((HIDDEN / 'baseline.json').read_text())
        lc = {n: losses(n, runs[0][n]['forecasts']) for n in series_names()}
        lb = {n: losses(n, base[n]) for n in series_names()}
        raw, imps = score_from(lc, lb)
        lo, hi = bootstrap(lc, lb)
        result.update(score=raw if gate_ok else 0.0, raw_score=raw, ci_low=lo, ci_high=hi,
                      **{f'improvement_{n}': v for n, v in imps.items()},
                      seconds_run1=round(secs[0], 1))
        details.update(improvements=imps, ci=[lo, hi],
                       mean_loss={n: sum(lc[n]) / len(lc[n]) for n in lc},
                       mean_loss_baseline={n: sum(lb[n]) / len(lb[n]) for n in lb},
                       seconds={n: runs[0][n]['seconds'] for n in series_names()})
    else:
        result.update(score=0.0, raw_score=0.0)
    result['reward'] = result['score']
    (out / 'reward.json').write_text(json.dumps(result, indent=2))
    details.update(result=result)
    (out / 'grade.json').write_text(json.dumps(details, indent=2))
    return details


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--agent-repo', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--make-baseline', action='store_true')
    a = ap.parse_args()
    d = grade(a.agent_repo, a.out, a.make_baseline)
    if a.make_baseline:
        return
    for name, g in d['gates'].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {name}")
        for p in (g.get('problems') or [])[:10]:
            print('      ', p)
    r = d['result']
    print(f"GATE {'PASS' if r['gate'] else 'FAIL'}  score {r['score']:.3f}  raw "
          f"{r['raw_score']:.3f}  CI [{r.get('ci_low')}, {r.get('ci_high')}]")


if __name__ == '__main__':
    main()
