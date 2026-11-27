"""Measure fp accuracy on the published points and time on the timing workload.

  python /workloads/measure.py                       # the mpmath in /app
  python /workloads/measure.py --baseline /tmp/orig  # also compare with a saved
                                                     # copy of the original
                                                     # (a directory holding mpmath/)

Accuracy: lre = log10(relative error) clipped to [-16, 0] against the 50-digit
oracle values in visible.json (non-finite values and exceptions count as 0);
the grader computes the same on its hidden points. Timing: seconds for the
timing.json points, median of 5 runs, each in a fresh process on one CPU.
"""

import argparse
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
from decimal import Decimal, getcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
FUNCS = ('hyp1f1', 'besselk', 'struveh', 'besselj')

CHILD = r'''
import json, sys, time
from mpmath import fp
mode, func, path = sys.argv[1:4]
pts = [[float(a) for a in p["args"]] for p in json.load(open(path))[func]]
f = getattr(fp, func)
if mode == "eval":
    out = []
    for a in pts:
        try:
            v = f(*a)
            out.append(repr(v) if isinstance(v, float) else "TYPE:" + type(v).__name__)
        except Exception as e:
            out.append("EXC:" + type(e).__name__)
    print(json.dumps(out))
else:
    t = time.perf_counter()
    for _ in range(int(sys.argv[4])):
        for a in pts:
            try:
                f(*a)
            except Exception:
                pass
    print(time.perf_counter() - t)
'''


def run(root, *args):
    env = dict(os.environ, PYTHONPATH=str(root))
    cmd = [sys.executable, '-c', CHILD, *args]
    if shutil.which('taskset'):
        cmd = ['taskset', '-c', '0', *cmd]
    try:
        return subprocess.run(cmd, env=env, capture_output=True, text=True, check=True).stdout
    except subprocess.CalledProcessError as e:
        raise SystemExit(e.stderr)


def lre(value, ref):
    try:
        v = float(value)
    except ValueError:
        return 0.0
    if not math.isfinite(v):
        return 0.0
    getcontext().prec = 40
    e = abs((Decimal(repr(v)) - Decimal(ref)) / Decimal(ref))
    return -16.0 if e == 0 else max(-16.0, min(0.0, float(e.log10())))


def report(root, reps=60):
    vis = json.loads((HERE / 'visible.json').read_text())
    res = {}
    for func in FUNCS:
        vals = json.loads(run(root, 'eval', func, str(HERE / 'visible.json')))
        refs = [p['ref'] for p in vis[func]]
        ls = [lre(v, r) for v, r in zip(vals, refs)]
        times = [float(run(root, 'time', func, str(HERE / 'timing.json'), str(reps)))
                 for _ in range(5)]
        res[func] = {'mean_lre': statistics.mean(ls), 'worst_lre': max(ls),
                     'seconds': statistics.median(times), 'lre': ls}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='/app', help='directory holding mpmath/')
    ap.add_argument('--baseline', help='directory holding the original mpmath/')
    a = ap.parse_args()
    cur = report(a.root)
    base = report(a.baseline) if a.baseline else None
    for func in FUNCS:
        c = cur[func]
        line = f"{func:8s} mean lre {c['mean_lre']:7.2f}  worst {c['worst_lre']:6.2f}  time {c['seconds']:.3f}s"
        if base:
            b = base[func]
            gain = statistics.mean(x - y for x, y in zip(b['lre'], c['lre']))
            line += f"  | improvement {gain:+.2f} digits, time ratio {c['seconds'] / b['seconds']:.2f}x"
        print(line)


if __name__ == '__main__':
    main()
