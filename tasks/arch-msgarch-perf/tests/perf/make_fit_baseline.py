"""Generate fit_baseline.json: the fixed hidden datasets of the fit score.

Run once, inside the verifier image (it uses the starting implementation in
/opt/base-venv, single-threaded):

  python /tests/perf/make_fit_baseline.py --out /tests/perf/fit_baseline.json

For each fit workload it draws FIT_PER_WORKLOAD seeds, fits the starting
implementation on each and records its log-likelihood and constraint slack.
The starting implementation is deterministic (bit-identical across runs with
one thread), so these values stand in for refitting it at every grading.
"""

import argparse
import concurrent.futures as cf
import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

import workloads as W

HERE = Path(__file__).resolve().parent
BASE_PY = os.environ.get('LHB_BASE_PY', '/opt/base-venv/bin/python')
FIT_PER_WORKLOAD = 10
ENV = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')


def run(args):
    subprocess.run([BASE_PY, str(HERE / 'worker.py'), *args], check=True, env=ENV,
                   cwd='/')


def one(wl, seed, tmp):
    f = tmp / f'{wl}_{seed}_fit.json'
    run(['fitset', '--workload', wl, '--seeds', str(seed), '--out', str(f)])
    fit = json.loads(f.read_text())[0]
    items = tmp / f'{wl}_{seed}_items.json'
    items.write_text(json.dumps([fit]))
    e = tmp / f'{wl}_{seed}_eval.json'
    run(['evalset', '--workload', wl, '--items', str(items), '--out', str(e)])
    ev = json.loads(e.read_text())[0]
    return wl, {'seed': seed, 'llf': fit['llf'], 'params': fit['params'],
                'llf_at_params': ev['llf'], 'constraint_slack': ev['constraint_slack']}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args()
    fits = [w for w in W.WORKLOADS if w.startswith('fit')]
    jobs = [(w, secrets.randbits(62)) for w in fits for _ in range(FIT_PER_WORKLOAD)]
    out = {w: [] for w in fits}
    with tempfile.TemporaryDirectory() as t, cf.ThreadPoolExecutor(a.jobs) as ex:
        for wl, rec in ex.map(lambda j: one(*j, Path(t)), jobs):
            out[wl].append(rec)
            print(wl, rec['seed'], round(rec['llf'], 6), flush=True)
    Path(a.out).write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
