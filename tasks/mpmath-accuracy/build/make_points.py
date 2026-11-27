"""Evaluation points and 50-digit oracle values (host side, pristine mpmath).

  python make_points.py OUT_DIR

Writes, for each function, three disjoint sets drawn from the same region mix
with different seeds:
  hidden   1500 points (grader only, never in the agent image)
  visible   300 points (given to the agent, with oracle values)
  timing    200 points (the fixed speed workload, given to the agent)
Arguments are float64 values; the oracle is the function evaluated at those
exact binary values with mpmath's mp context at 50 significant digits, kept to
30 digits. Points whose true value is not representable in float64 range
(|f| outside 1e-300..1e300) are redrawn, and no point occurs twice across
the three sets.

Regions (where the starting fp implementation loses accuracy, measured first):
  hyp1f1(a, b, x)  a in [-10, 10], b in [0.5, 10]; x: 55% in [-80, -5]
                   (cancellation in the series), 25% in [-5, 5], 20% in [5, 60]
  besselk(nu, x)   nu: 70% in [0, 20], 30% integer or half-integer; x: 50% in
                   [0.3, 12], 20% in [0.01, 0.3], 15% near x = nu, 15% in [12, 60]
  struveh(nu, x)   nu: 60% in [0, 5], 40% integer 0..5; x: 55% in [15, 80]
                   (large argument), 25% in [5, 15], 20% in [0, 5]
  besselj(nu, x)   nu in [0, 60]; x: 35% near the transition x = nu (within 3),
                   30% within a relative 1e-12..1e-4 of a zero j(nu, k), k <= 12,
                   35% in [50, 250] (large argument)
"""

import json
import random
import sys
from pathlib import Path

from mpmath import mp

mp.dps = 50
FUNCS = ('hyp1f1', 'besselk', 'struveh', 'besselj')
SIZES = {'hidden': 1500, 'visible': 300, 'timing': 200}
SEEDS = {'hidden': 70001, 'visible': 70002, 'timing': 70003}


def draw(name, r):
    U = r.uniform
    p = r.random()
    if name == 'hyp1f1':
        a, b = U(-10, 10), U(0.5, 10)
        x = U(-80, -5) if p < .55 else U(-5, 5) if p < .80 else U(5, 60)
        return (a, b, x)
    if name == 'besselk':
        nu = U(0, 20) if r.random() < .7 else r.randint(0, 40) / 2
        if p < .5:
            x = U(0.3, 12)
        elif p < .7:
            x = U(0.01, 0.3)
        elif p < .85:
            x = nu + U(-2, 2)
            while x < 0.01:          # redraw (clipping made repeated points)
                x = nu + U(-2, 2)
        else:
            x = U(12, 60)
        return (nu, x)
    if name == 'struveh':
        nu = U(0, 5) if r.random() < .6 else float(r.randint(0, 5))
        x = U(15, 80) if p < .55 else U(5, 15) if p < .80 else U(0, 5)
        return (nu, x)
    if name == 'besselj':
        nu = U(0, 60)
        if p < .35:
            x = nu + U(-3, 3)
            while x <= 0:
                x = nu + U(-3, 3)
        elif p < .65:
            z = float(mp.besseljzero(mp.mpf(nu), r.randint(1, 12)))
            x = z * (1 + r.choice((-1, 1)) * 10 ** U(-12, -4))
        else:
            x = U(50, 250)
        return (nu, x)
    raise ValueError(name)


def oracle(name, args):
    f = getattr(mp, name)
    v = f(*[mp.mpf(a) for a in args])
    if mp.im(v) != 0:
        return None
    v = mp.re(v)
    if not (mp.mpf('1e-300') < abs(v) < mp.mpf('1e300')):
        return None
    return mp.nstr(v, 30)


def main():
    out = Path(sys.argv[1])
    seen = {name: set() for name in FUNCS}   # the three sets are disjoint, no repeats
    for kind, n in SIZES.items():
        sets = {}
        for name in FUNCS:
            r = random.Random(f'{SEEDS[kind]}-{name}')
            pts = []
            while len(pts) < n:
                args = draw(name, r)
                if args in seen[name]:
                    continue
                ref = oracle(name, args)
                if ref is not None:
                    seen[name].add(args)
                    pts.append({'args': [repr(a) for a in args], 'ref': ref})
            sets[name] = pts
            print(kind, name, len(pts), flush=True)
        (out / f'{kind}.json').write_text(json.dumps(sets, indent=0))


if __name__ == '__main__':
    main()
