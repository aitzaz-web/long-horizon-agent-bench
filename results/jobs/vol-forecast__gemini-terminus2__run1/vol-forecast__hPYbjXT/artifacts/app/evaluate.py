"""Local check on the visible data (a stand-in for the hidden test, not the grader).

Holds out the last 25% of each visible series, feeds it to forecaster.forecast
one day at a time exactly like the grader, and reports the QLIKE improvement
over the GARCH(1,1) baseline (both computed here).

  python evaluate.py            # all series
  python evaluate.py --step 5   # only every 5th held-out day (faster)
"""

import argparse
import importlib
import math
import time
from pathlib import Path

import numpy as np
from arch import arch_model

HERE = Path(__file__).resolve().parent


def baseline(r):
    res = arch_model(r, mean="Constant", vol="GARCH", p=1, q=1, dist="normal",
                     rescale=False).fit(disp="off", show_warning=False)
    return float(res.forecast(horizon=1, reindex=False).variance.values[-1, 0])


def qlike(r, h, floor):
    x = max(r * r, floor) / h
    return x - math.log(x) - 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", type=int, default=1)
    a = ap.parse_args()
    fc = importlib.import_module("forecaster")
    imps = []
    for path in sorted((HERE / "data").glob("*.csv")):
        r = np.loadtxt(path, skiprows=1)
        n0 = int(len(r) * 0.75)
        floor = (0.01 * r[:n0].std(ddof=1)) ** 2
        lc, lb, t0 = [], [], time.time()
        for t in range(n0, len(r), a.step):
            h = float(fc.forecast(r[:t].copy()))
            assert math.isfinite(h) and h > 0, h
            lc.append(qlike(r[t], h, floor))
            lb.append(qlike(r[t], baseline(r[:t]), floor))
        imp = 100 * (np.mean(lb) - np.mean(lc)) / np.mean(lb)
        imps.append(imp)
        print(f"{path.stem}: {len(lc)} days, improvement {imp:+.3f}% ({time.time() - t0:.0f} s)")
    print(f"mean improvement {np.mean(imps):+.3f}%")


if __name__ == "__main__":
    main()
