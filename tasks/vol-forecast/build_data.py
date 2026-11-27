"""Build the task's data from arch.data (run once, on the host, with the arch
source tarball). Not shipped in any image.

  python build_data.py <arch source dir>

Series: daily S&P 500 and NASDAQ (adjusted close), WTI spot and the VIX
level, 1999-2018/1986-2019/2014-2019 as in arch.data. Each becomes 100 x log
differences (non-positive or missing prices dropped), multiplied by a random
factor in [0.5, 2] (so levels do not identify the series) and given an
anonymous name in random order. The first 75% of each series goes to
environment/app/data/<name>.csv (the agent sees it), the rest to
tests/hidden/<name>.csv (the grader only). No dates are kept.
"""

import gzip
import json
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = [('sp500', 'sp500/sp500.csv.gz', 'Adj Close'),
           ('nasdaq', 'nasdaq/nasdaq.csv.gz', 'Adj Close'),
           ('wti', 'wti/wti.csv.gz', 'DCOILWTICO'),
           ('vix', 'vix/vix.csv.gz', 'vix')]
VISIBLE = 0.75


def prices(path, column):
    with gzip.open(path, 'rt') as f:
        header = f.readline().strip().split(',')
        j = header.index(column)
        out = []
        for line in f:
            v = line.strip().split(',')[j]
            try:
                x = float(v)
            except ValueError:
                continue
            if x > 0 and math.isfinite(x):
                out.append(x)
    return out


def main():
    data_dir = Path(sys.argv[1]) / 'arch' / 'data'
    rng = random.Random(20261126)
    names = [f'series_{c}' for c in 'abcd']
    rng.shuffle(names)
    meta = {}
    for (src, rel, col), name in zip(SOURCES, names):
        p = prices(data_dir / rel, col)
        scale = rng.uniform(0.5, 2.0)
        r = [100 * math.log(b / a) * scale for a, b in zip(p[:-1], p[1:])]
        n_vis = int(len(r) * VISIBLE)
        for path, part in ((HERE / 'environment' / 'app' / 'data' / f'{name}.csv', r[:n_vis]),
                           (HERE / 'tests' / 'hidden' / f'{name}.csv', r[n_vis:])):
            path.write_text('return\n' + ''.join(f'{x:.10f}\n' for x in part))
        meta[name] = {'source': src, 'scale': scale, 'n_visible': n_vis,
                      'n_hidden': len(r) - n_vis}
        print(name, src, len(r), n_vis, round(scale, 3))
    (HERE / 'tests' / 'hidden' / 'meta.json').write_text(json.dumps(meta, indent=1))


if __name__ == '__main__':
    main()
