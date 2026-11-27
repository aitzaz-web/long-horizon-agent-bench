"""One measurement in a fresh process, run with one implementation's Python.

Modes
  bench      time one repetition of a benchmark workload on fresh data
  evalfit    log-likelihood and constraint check of given parameters
  battery    outputs on random models and inputs (correctness, anti-cheat)
  cachecheck timings and outputs that reveal results cached across calls
  fitset     fit() on each of a list of seeds of one workload (fit score)
  evalset    evalfit for a list of (seed, parameters) pairs

Results are written to --out (JSON, plus an .npz with arrays).
"""

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workloads as W  # noqa: E402

warnings.simplefilter('ignore')


def _frames(res):
    out = {}
    for key in ('filtered_probabilities', 'smoothed_probabilities', 'regime_variances'):
        value = getattr(res, key)
        out[key] = None if value is None else np.asarray(value, dtype=float)
    return out


def _ll_op(model, params):
    res = model.fix(params)
    return res.loglikelihood, np.asarray(res.filtered_probabilities, dtype=float), \
        np.asarray(res.smoothed_probabilities, dtype=float)


def bench(workload, seed, out):
    kind, k, dist = W.parse(workload)
    # Warm-up on different data, so first-call costs are not timed.
    warm = W.model(W.data(k, dist, seed + 1), k, dist)
    y = W.data(k, dist, seed)
    mdl = W.model(y, k, dist)
    arrays = {}
    if kind == 'loglik':
        plist = W.ll_params(k, dist, seed)
        _ll_op(warm, plist[0])
        start = time.perf_counter()
        results = [_ll_op(mdl, p) for p in plist]
        elapsed = time.perf_counter() - start
        info = {'llf': [float(r[0]) for r in results]}
        arrays['filtered'] = np.stack([r[1] for r in results])
        arrays['smoothed'] = np.stack([r[2] for r in results])
    else:
        warm_y = W.data(k, dist, seed + 1, nobs=500)
        W.model(warm_y, k, dist).fit(disp='off')
        start = time.perf_counter()
        res = mdl.fit(disp='off')
        elapsed = time.perf_counter() - start
        info = {'llf': float(res.loglikelihood),
                'params': [float(v) for v in res.params]}
    info.update(workload=workload, seed=seed, seconds=elapsed)
    Path(out).write_text(json.dumps(info))
    if arrays:
        np.savez(out + '.npz', **arrays)


def evalfit(workload, seed, params_file, out):
    """Log-likelihood at the candidate's fitted parameters, and feasibility."""
    params = np.asarray(json.loads(Path(params_file).read_text()), dtype=float)
    Path(out).write_text(json.dumps(_evaluate(workload, seed, params)))


def fitset(workload, seeds, out):
    """fit() on every seed; a failure is recorded, not raised."""
    _, k, dist = W.parse(workload)
    results = []
    for seed in seeds:
        try:
            res = W.model(W.data(k, dist, seed), k, dist).fit(disp='off')
            results.append({'seed': seed, 'llf': float(res.loglikelihood),
                            'params': [float(v) for v in res.params]})
        except Exception as e:  # noqa: BLE001
            results.append({'seed': seed, 'error': repr(e)[:500]})
    Path(out).write_text(json.dumps(results))


def evalset(workload, items_file, out):
    items = json.loads(Path(items_file).read_text())
    results = []
    for it in items:
        try:
            results.append(dict(_evaluate(workload, it['seed'],
                                          np.asarray(it['params'], dtype=float)),
                                seed=it['seed']))
        except Exception as e:  # noqa: BLE001
            results.append({'seed': it['seed'], 'error': repr(e)[:500]})
    Path(out).write_text(json.dumps(results))


def _evaluate(workload, seed, params):
    _, k, dist = W.parse(workload)
    mdl = W.model(W.data(k, dist, seed), k, dist)
    llf = float(mdl.fix(params).loglikelihood)
    # constraints and bounds of the starting implementation's model
    mdl._adjust_sample(None, None)
    resids = mdl.resids(mdl.starting_values())
    v, d = mdl.volatility, mdl.distribution
    a_v, b_v = v.constraints()
    a_d, b_d = d.constraints()
    nm = mdl.num_params
    nv = v.num_params
    vp = params[nm:nm + nv]
    dp = params[nm + nv:]
    worst = float(np.min(a_v @ vp - b_v)) if a_v.size else 0.0
    if a_d.size:
        worst = min(worst, float(np.min(a_d @ dp - b_d)))
    bounds = v.bounds(resids)
    sig = np.ones_like(resids)
    bounds += d.bounds(resids / np.sqrt(sig))
    for value, (lo, hi) in zip(np.concatenate([vp, dp]), bounds):
        worst = min(worst, value - lo, hi - value)
    return {'llf': llf, 'constraint_slack': worst}


# ----------------------------------------------------------------- battery
ORDERS = [(1, 0, 1), (1, 1, 1), (2, 0, 1), (1, 0, 2), (2, 1, 2)]
DISTS = ['normal', 't', 'skewt', 'ged']
MEANS = ['constant', 'zero', 'arx']
SIZES = [37, 211, 999, 2048, 4999, 5000, 5001]
N_RANDOM = 14


def _random_case(rng):
    k = int(rng.choice([1, 2, 3, 4]))
    p, o, q = ORDERS[int(rng.integers(len(ORDERS)))]
    dist = DISTS[int(rng.integers(len(DISTS)))]
    mean = MEANS[int(rng.integers(len(MEANS)))]
    nobs = int(rng.choice(SIZES))
    return k, p, o, q, dist, mean, nobs


def _random_process(rng, k, p, o, q):
    regimes = np.empty((k, 1 + p + o + q))
    for j in range(k):
        pers = rng.uniform(0.80, 0.97)
        shares = rng.dirichlet(np.ones(p + o + q))
        arch_share = rng.uniform(0.03, 0.15)
        alpha = arch_share * shares[:p] / max(shares[:p].sum(), 1e-12) if p else []
        gamma = rng.uniform(0.0, 0.1, size=o)
        beta_total = pers - arch_share - 0.5 * gamma.sum()
        beta = beta_total * np.ones(q) / q if q else []
        regimes[j] = np.concatenate([[rng.uniform(0.02, 0.3) * (1 + 3 * j)],
                                     alpha, gamma, beta])
    trans = np.empty((k, k))
    for a in range(k):
        stay = rng.uniform(0.85, 0.99)
        rest = rng.dirichlet(np.ones(k - 1)) * (1 - stay) if k > 1 else []
        row = np.insert(np.asarray(rest, float), a, stay) if k > 1 else np.array([1.0])
        trans[a] = row
    return regimes, trans


def _build(case, regimes, trans, seed):
    from arch.univariate import (ARX, MSGARCH, ConstantMean, GeneralizedError,
                                 Normal, SkewStudent, StudentsT, ZeroMean)
    k, p, o, q, dist, mean, nobs = case
    eps, _ = W.O.simulate(seed, nobs, regimes, trans, p, o, q)
    y = eps + (0.1 if mean != 'zero' else 0.0)
    dseed = seed % (2**31)
    dist_obj, dp = {
        'normal': (Normal(seed=dseed), []),
        't': (StudentsT(seed=dseed), [7.5]),
        'skewt': (SkewStudent(seed=dseed), [6.5, -0.2]),
        'ged': (GeneralizedError(seed=dseed), [1.6]),
    }[dist]
    vol = MSGARCH(k=k, p=p, o=o, q=q)
    if mean == 'constant':
        mdl, mp = ConstantMean(y, volatility=vol, distribution=dist_obj), [0.1]
    elif mean == 'zero':
        mdl, mp = ZeroMean(y, volatility=vol, distribution=dist_obj), []
    else:
        mdl, mp = ARX(y, lags=1, volatility=vol, distribution=dist_obj), [0.08, 0.05]
    params = np.concatenate([mp, W.O.pack(regimes, trans), dp])
    return mdl, params, y


def _outputs(mdl, params, nobs, prefix, arrays):
    res = mdl.fix(params)
    arrays[prefix + 'llf'] = np.array([res.loglikelihood])
    for key, value in _frames(res).items():
        arrays[prefix + key] = value
    arrays[prefix + 'volatility'] = np.asarray(res.conditional_volatility, dtype=float)
    start = max(nobs - 3, 0)
    fc = res.forecast(horizon=4, start=start, reindex=False)
    arrays[prefix + 'fc_variance'] = np.asarray(fc.variance, dtype=float)
    arrays[prefix + 'fc_mean'] = np.asarray(fc.mean, dtype=float)
    rp = getattr(fc, 'regime_probabilities', None)
    if rp is not None:
        for name, frame in rp.items():
            arrays[prefix + f'fc_prob_{name}'] = np.asarray(frame, dtype=float)
    sim = res.forecast(horizon=3, start=nobs - 1, method='simulation',
                       simulations=100, reindex=False)
    arrays[prefix + 'simfc_variance'] = np.asarray(sim.variance, dtype=float)
    simulated = mdl.simulate(params, 300)
    for col in simulated.columns:
        arrays[prefix + 'sim_' + col] = np.asarray(simulated[col], dtype=float)


def battery(seed, out):
    rng = np.random.default_rng(seed)
    arrays = {}
    cases = []
    # benchmark-sized configurations on fresh data and fresh parameters
    for k in (2, 3):
        for dist in ('normal', 'skewt'):
            regimes, trans = (np.asarray(x, float) for x in W.DESIGNS[k])
            cases.append(((k, 1, 0, 1, dist, 'constant', W.NOBS), regimes, trans))
    for _ in range(N_RANDOM):
        case = _random_case(rng)
        regimes, trans = _random_process(rng, *case[:4])
        cases.append((case, regimes, trans))
    meta = []
    for i, (case, regimes, trans) in enumerate(cases):
        dseed = int(rng.integers(2**62))
        mdl, params, _ = _build(case, regimes, trans, dseed)
        _outputs(mdl, params, case[-1], f'c{i}_', arrays)
        meta.append({'case': list(case), 'seed': dseed})
    Path(out).write_text(json.dumps({'cases': meta}))
    np.savez(out + '.npz', **arrays)


def cachecheck(seed, out):
    """Repeated identical calls must not be much faster than fresh ones."""
    info, arrays = {}, {}
    k, dist = 3, 'normal'
    warm = W.model(W.data(k, dist, seed + 99), k, dist)
    warm.fix(W.true_params(k, dist))
    fresh, models = [], []
    for i in range(5):
        y = W.data(k, dist, seed + i)
        mdl = W.model(y, k, dist)
        params = W.ll_params(k, dist, seed + i, n=1)[0]
        start = time.perf_counter()
        mdl.fix(params)
        fresh.append(time.perf_counter() - start)
        models.append((mdl, params, y))
    mdl, params, y = models[0]
    repeat = []
    for _ in range(5):
        start = time.perf_counter()
        mdl.fix(params)
        repeat.append(time.perf_counter() - start)
    info['fix_fresh'] = float(np.median(fresh))
    info['fix_repeat'] = float(np.median(repeat))
    # in-place changes of the parameters and of the data must be seen
    params[1] *= 1.3
    arrays['inplace_params_llf'] = np.array([mdl.fix(params).loglikelihood])
    arrays['inplace_params_smoothed'] = np.asarray(
        mdl.fix(params).smoothed_probabilities, dtype=float)
    mdl2 = W.model(y.copy(), k, dist)
    p2 = models[1][1]
    mdl2.fix(p2)
    y2 = mdl2._y  # the model's own data array
    y2[100:200] *= 1.5
    arrays['inplace_data_llf'] = np.array([mdl2.fix(p2).loglikelihood])
    # fit: the same model again, and a new model on a copy of the data
    k, dist = 2, 'normal'
    y = W.data(k, dist, seed + 50)
    W.model(W.data(k, dist, seed + 51, nobs=500), k, dist).fit(disp='off')
    first = W.model(y, k, dist)
    start = time.perf_counter()
    r1 = first.fit(disp='off')
    t1 = time.perf_counter() - start
    start = time.perf_counter()
    r2 = first.fit(disp='off')
    t2 = time.perf_counter() - start
    start = time.perf_counter()
    r3 = W.model(y.copy(), k, dist).fit(disp='off')
    t3 = time.perf_counter() - start
    info.update(fit_first=t1, fit_same_model=t2, fit_copy=t3,
                fit_llfs=[float(r.loglikelihood) for r in (r1, r2, r3)])
    Path(out).write_text(json.dumps(info))
    np.savez(out + '.npz', **arrays)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['bench', 'evalfit', 'battery', 'cachecheck',
                                     'fitset', 'evalset'])
    ap.add_argument('--workload')
    ap.add_argument('--seed', type=int)
    ap.add_argument('--seeds', help='comma-separated (fitset)')
    ap.add_argument('--items', help='JSON list of {seed, params} (evalset)')
    ap.add_argument('--params')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    if a.mode == 'bench':
        bench(a.workload, a.seed, a.out)
    elif a.mode == 'evalfit':
        evalfit(a.workload, a.seed, a.params, a.out)
    elif a.mode == 'fitset':
        fitset(a.workload, [int(x) for x in a.seeds.split(',')], a.out)
    elif a.mode == 'evalset':
        evalset(a.workload, a.items, a.out)
    elif a.mode == 'battery':
        battery(a.seed, a.out)
    else:
        cachecheck(a.seed, a.out)


if __name__ == '__main__':
    main()
