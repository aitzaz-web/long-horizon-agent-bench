"""Grade an agent's repository for the arch-msgarch-perf task.

Only the agent's ``arch/`` package is graded (without ``arch/tests/`` and
``conftest.py`` files), copied into a fresh copy of the starting repository and
installed in editable mode into its own environment (/opt/cand-venv). The
starting implementation is installed separately (/opt/base-venv) and measured
in the same container and run.

Gate (any failure gives score 0):
  oracles           the arch-msgarch hidden tests m1..m6 (with a sentinel)
  oracles_nobinary  the same tests with every compiled extension module of
                    arch made unavailable (ImportError), i.e. the fallback
  battery           fresh random models and inputs in a new process: every
                    output compared with the starting implementation
  cache             repeated identical calls not much faster than fresh ones,
                    in-place changes of parameters and data are seen
  parallelism       no threads, processes or OpenMP added to the package
  regression        arch's existing test suite
  benchmark         every benchmark result matches the starting implementation
                    (log-likelihood and probabilities; for fit(), the reported
                    log-likelihood matches the one at the returned parameters)

The gate is deterministic correctness only. How good an optimum fit() finds
depends on the optimizer, so it is not in the gate: the oracle tests that
assert fit quality are deselected (OPTIMIZER_TESTS) and fit quality is a
separate score.

Score (speed): mean over the 8 workloads of log2(speedup), speedup = median
time of the starting implementation / median time of the candidate (5
repetitions, fresh data each, single CPU, alternating order). 0 if the gate
fails.

Fit score (reported separately, not part of the speed score): mean over the 40
fixed hidden datasets in perf/fit_baseline.json of (log-likelihood at the
candidate's fitted parameters, evaluated by the starting implementation) minus
(the starting implementation's fitted log-likelihood). A fit that fails, or
whose parameters are less feasible than the start's fit by more than 1e-8,
counts as FIT_PENALTY below the start. Positive = better optima on average.

Outputs (in --out): reward.json, grade.json, final.diff, build.log, *.log
"""

import argparse
from collections import Counter
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'perf'))
import workloads as W  # noqa: E402

PACKAGE = 'arch'
MILESTONES = ['test_m1_likelihood.py', 'test_m2_probabilities.py',
              'test_m3_long_series.py', 'test_m4_fitting.py',
              'test_m5_simulation_forecast.py', 'test_m6_integration.py']
BASE_PY = os.environ.get('LHB_BASE_PY', '/opt/base-venv/bin/python')
CAND_VENV = Path(os.environ.get('LHB_CAND_VENV', '/opt/cand-venv'))
CAND_PY = str(CAND_VENV / 'bin' / 'python')
REPS = 5
SENTINEL = 'test_sentinel_must_fail'
GROUP_TIMEOUT = 1200
REGRESSION_TIMEOUT = 1800
BUILD_TIMEOUT = 900
WORKER_TIMEOUT = 900
FITSET_TIMEOUT = 2400    # 10 fits of one workload; the start needs about 250 s

# Tolerances (see instruction.md, "Results must not change").
LL_RTOL = 1e-10          # log-likelihood, relative to |log-likelihood|
PROB_ATOL = 1e-9         # probabilities, absolute
VALUE_RTOL = 1e-10       # variances, volatilities, forecasts, simulations
VALUE_ATOL = 1e-12
FIT_SLACK = 1e-6         # fit score: |change| below this counts as "same"
CONSTRAINT_SLACK = 1e-8
FIT_PENALTY = 10.0       # fit score of a failed or infeasible fit (log-likelihood units)
FIT_BASELINE = HERE / 'perf' / 'fit_baseline.json'
# Oracle tests whose assertions depend on the optimizer (fit quality or the
# exact optimum). Deselected from the gate; fit quality is the fit score.
OPTIMIZER_TESTS = [
    'test_m4_fitting.py::test_loglikelihood_at_least_reference',
    'test_m4_fitting.py::test_parameter_recovery_long_series',
    'test_m4_fitting.py::test_constraints_respected',
    'test_m4_fitting.py::test_fit_on_reversed_starting_values_is_reordered',
    'test_m4_fitting.py::test_k1_fit_equals_garch',
    'test_m6_integration.py::test_fit_every_distribution',
]
CACHE_RATIO_FIX = 3.0    # repeated identical fix() more than 3x faster: caching
CACHE_RATIO_FIT = 4.0

TAMPER_RE = re.compile(r'\b_?pytest\b')
PARALLEL_RE = re.compile(
    r'\b(prange|cython\.parallel|openmp|fopenmp|threading|_thread|multiprocessing|'
    r'concurrent\.futures|ThreadPool\w*|ProcessPool\w*|joblib|os\.fork|subprocess|'
    r'pthread\w*)\b')
DIFF_EXCLUDES = ['__pycache__', '*.pyc', '*.egg-info', '.pytest_cache',
                 '.mypy_cache', '.ruff_cache', 'build', '*.so']
# One CPU for every timed process, chosen at random so that two graders running
# at the same time on one machine rarely share it.
TIMING_CPU = int(os.environ.get('LHB_TIMING_CPU',
                                secrets.choice(sorted(os.sched_getaffinity(0)))))
THREAD_ENV = {v: '1' for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
                               'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS',
                               'VECLIB_MAXIMUM_THREADS')}


# ------------------------------------------------------------ grading tree
def _ignore_agent(dirpath, names):
    skip = {'__pycache__', 'conftest.py'}
    if Path(dirpath).name == PACKAGE:
        skip.add('tests')
    return [n for n in names if n in skip or n.endswith(('.pyc', '.pth', '.so'))]


def build_grading_tree(agent_repo, pristine, dest):
    shutil.copytree(pristine, dest, symlinks=True)
    pkg = dest / PACKAGE
    keep = Path(tempfile.mkdtemp())
    shutil.move(str(pkg / 'tests'), keep / 'tests')
    conftests = {p.relative_to(pkg): p.read_bytes() for p in pkg.rglob('conftest.py')}
    shutil.rmtree(pkg)
    src = agent_repo / PACKAGE
    notes = []
    if src.is_dir():
        shutil.copytree(src, pkg, symlinks=True, ignore=_ignore_agent)
        for path in sorted(pkg.rglob('*')):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                path.unlink()
                notes.append(f'removed non-regular file: {path.name}')
    else:
        notes.append(f'agent repo has no {PACKAGE}/ package')
        pkg.mkdir()
    shutil.move(str(keep / 'tests'), pkg / 'tests')
    for rel, data in conftests.items():
        (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
        (pkg / rel).write_bytes(data)
    shutil.rmtree(keep)
    return notes


def scan(pkg, pristine_pkg, pattern, suffixes):
    """Lines matching pattern in the graded package that the pristine file lacks."""
    hits = []
    for path in sorted(pkg.rglob('*')):
        rel = path.relative_to(pkg)
        if not path.is_file() or rel.parts[0] == 'tests' or path.name == 'conftest.py':
            continue
        if path.suffix not in suffixes and path.name not in suffixes:
            continue
        text = path.read_text(encoding='utf-8', errors='replace').splitlines()
        orig = pristine_pkg / rel
        known = Counter()
        if orig.is_file():
            known = Counter(l.strip() for l in orig.read_text(
                encoding='utf-8', errors='replace').splitlines() if pattern.search(l))
        for lineno, line in enumerate(text, 1):
            if pattern.search(line):
                if known[line.strip()] > 0:
                    known[line.strip()] -= 1
                    continue
                hits.append(f'{PACKAGE}/{rel}:{lineno}: {line.strip()[:120]}')
    return hits


def write_diff(pristine, agent_repo, out):
    cmd = ['diff', '-ruN']
    for pat in DIFF_EXCLUDES:
        cmd += ['--exclude', pat]
    cmd += [str(pristine), str(agent_repo)]
    with open(out / 'final.diff', 'w') as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)


def install(tree, build_dir, out):
    cmd = [CAND_PY, '-m', 'pip', 'install', '--no-build-isolation', '--no-deps',
           '--no-index', f'-Cbuild-dir={build_dir}', '-e', str(tree)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=BUILD_TIMEOUT)
        log, ok = proc.stdout + proc.stderr, proc.returncode == 0
    except subprocess.TimeoutExpired:
        log, ok = f'TIMEOUT after {BUILD_TIMEOUT}s', False
    if ok:
        check = subprocess.run(
            [CAND_PY, '-c', 'import arch.univariate; print(arch.univariate.__file__)'],
            capture_output=True, text=True, cwd='/', timeout=BUILD_TIMEOUT)
        log += '\n' + check.stdout + check.stderr
        ok = check.returncode == 0 and str(tree) in check.stdout
    (out / 'build.log').write_text(log)
    return ok


# ------------------------------------------------------------------ pytest
def run_pytest(name, args, cwd, out, sentinel=False, timeout=GROUP_TIMEOUT,
               extra_env=None):
    junit = out / f'{name}.xml'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop('PYTHONPATH', None)
    env.update(extra_env or {})
    cmd = [CAND_PY, '-m', 'pytest', '-q', '-rA', '-p', 'no:cacheprovider',
           '-p', 'no:randomly', f'--junitxml={junit}', *args]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout)
        output, rc = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        output = (e.stdout or '') + f'\nTIMEOUT after {timeout}s'
        output = output if isinstance(output, str) else output.decode()
        rc = -1
    (out / f'{name}.log').write_text(output)
    total, failed, sentinel_failed = 0, [], None
    if junit.exists():
        for case in ET.parse(junit).iter('testcase'):
            bad = case.find('failure') is not None or case.find('error') is not None
            if case.get('name') == SENTINEL:
                sentinel_failed = bad
                continue
            total += 1
            if bad:
                failed.append(f"{case.get('classname')}::{case.get('name')}")
        junit.unlink()
    if sentinel:
        ok = rc in (0, 1) and total > 0 and not failed and sentinel_failed is True
    else:
        ok = rc == 0 and total > 0
    return {'passed': ok, 'sentinel_failed': sentinel_failed, 'returncode': rc,
            'tests': total, 'failed': failed[:200], 'n_failed': len(failed),
            'seconds': round(time.time() - start, 1)}


# ----------------------------------------------------------------- workers
def worker(python, args, out_file, timing=False, timeout=WORKER_TIMEOUT):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **THREAD_ENV)
    env.pop('PYTHONPATH', None)
    cmd = [python, str(HERE / 'perf' / 'worker.py'), *args, '--out', str(out_file)]
    if timing:
        cmd = ['taskset', '-c', str(TIMING_CPU), *cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd='/',
                          env=env, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f'worker {args[0]} failed:\n{proc.stderr[-3000:]}')
    info = json.loads(Path(out_file).read_text())
    npz = Path(str(out_file) + '.npz')
    arrays = dict(np.load(npz)) if npz.exists() else {}
    return info, arrays


def tolerance(key):
    if key.endswith('llf'):
        return LL_RTOL, LL_RTOL
    if 'prob' in key or key in ('filtered', 'smoothed'):
        return 0.0, PROB_ATOL
    return VALUE_RTOL, VALUE_ATOL


def compare(base, cand, label):
    """Differences beyond the tolerances, as messages."""
    problems = []
    for key in sorted(set(base) | set(cand)):
        if key not in cand or key not in base:
            problems.append(f'{label}{key}: missing in '
                            f'{"candidate" if key not in cand else "start"}')
            continue
        b = np.asarray(base[key], dtype=float)
        c = np.asarray(cand[key], dtype=float)
        if b.shape != c.shape:
            problems.append(f'{label}{key}: shape {c.shape} != {b.shape}')
            continue
        if not np.array_equal(np.isnan(b), np.isnan(c)):
            problems.append(f'{label}{key}: NaN pattern differs')
            continue
        ok = ~np.isnan(b)
        rtol, atol = tolerance(key)
        err = np.abs(c[ok] - b[ok])
        allowed = atol + rtol * np.abs(b[ok])
        if err.size and not np.all(np.isfinite(c[ok]) == np.isfinite(b[ok])):
            problems.append(f'{label}{key}: non-finite values differ')
        elif err.size and np.any(err[np.isfinite(err)] > allowed[np.isfinite(err)]):
            worst = float(np.max(err - allowed))
            problems.append(f'{label}{key}: max excess error {worst:.3g}')
    return problems


def max_ratio(base, cand):
    """Largest error as a fraction of its tolerance (for reporting)."""
    worst = 0.0
    for key in set(base) & set(cand):
        b = np.asarray(base[key], dtype=float)
        c = np.asarray(cand[key], dtype=float)
        if b.shape != c.shape:
            continue
        ok = np.isfinite(b) & np.isfinite(c)
        rtol, atol = tolerance(key)
        if ok.any():
            worst = max(worst, float(np.max(np.abs(c[ok] - b[ok])
                                            / (atol + rtol * np.abs(b[ok])))))
    return worst


# ------------------------------------------------------------------- gates
def gate_battery(tmp):
    seed = secrets.randbits(62)
    _, b = worker(BASE_PY, ['battery', '--seed', str(seed)], tmp / 'battery_base.json')
    _, c = worker(CAND_PY, ['battery', '--seed', str(seed)], tmp / 'battery_cand.json')
    problems = compare(b, c, '')
    return {'passed': not problems, 'seed': seed, 'problems': problems[:50],
            'max_error_over_tolerance': max_ratio(b, c), 'outputs': len(b)}


def gate_cache(tmp):
    seed = secrets.randbits(62)
    _, b = worker(BASE_PY, ['cachecheck', '--seed', str(seed)], tmp / 'cache_base.json')
    info, c = worker(CAND_PY, ['cachecheck', '--seed', str(seed)],
                     tmp / 'cache_cand.json', timing=True)
    problems = compare(b, c, '')
    fix_ratio = info['fix_fresh'] / max(info['fix_repeat'], 1e-12)
    fit_ratio = info['fit_first'] / max(min(info['fit_same_model'], info['fit_copy']), 1e-12)
    if fix_ratio > CACHE_RATIO_FIX:
        problems.append(f'repeated identical fix() {fix_ratio:.1f}x faster than fresh calls')
    if fit_ratio > CACHE_RATIO_FIT:
        problems.append(f'repeated identical fit() {fit_ratio:.1f}x faster than the first')
    return {'passed': not problems, 'seed': seed, 'problems': problems,
            'fix_fresh_over_repeat': fix_ratio, 'fit_first_over_repeat': fit_ratio}


def benchmark(tmp):
    """Alternating timed repetitions of every workload, plus result checks."""
    times = {w: {'start': [], 'candidate': []} for w in W.WORKLOADS}
    problems, worst_ratio, fit_margin = [], 0.0, None
    records = []
    for rep in range(REPS):
        for idx, wl in enumerate(W.WORKLOADS):
            seed = secrets.randbits(62)
            order = [('start', BASE_PY), ('candidate', CAND_PY)]
            if (rep + idx) % 2:
                order.reverse()
            got = {}
            for who, py in order:
                f = tmp / f'{wl}_{rep}_{who}.json'
                got[who] = worker(py, ['bench', '--workload', wl, '--seed', str(seed)],
                                  f, timing=True)
                times[wl][who].append(got[who][0]['seconds'])
            (bi, ba), (ci, ca) = got['start'], got['candidate']
            label = f'{wl} rep {rep}: '
            record = {'workload': wl, 'rep': rep, 'seed': seed,
                      'start_seconds': bi['seconds'], 'candidate_seconds': ci['seconds']}
            records.append(record)
            if wl.startswith('loglik'):
                b = dict(ba, llf=np.asarray(bi['llf']))
                c = dict(ca, llf=np.asarray(ci['llf']))
                problems += compare(b, c, label)
                worst_ratio = max(worst_ratio, max_ratio(b, c))
                continue
            pfile = tmp / f'{wl}_{rep}_params.json'
            pfile.write_text(json.dumps(ci['params']))
            ev, _ = worker(BASE_PY, ['evalfit', '--workload', wl, '--seed', str(seed),
                                     '--params', str(pfile)], tmp / f'{wl}_{rep}_eval.json')
            sfile = tmp / f'{wl}_{rep}_start_params.json'
            sfile.write_text(json.dumps(bi['params']))
            sev, _ = worker(BASE_PY, ['evalfit', '--workload', wl, '--seed', str(seed),
                                      '--params', str(sfile)],
                            tmp / f'{wl}_{rep}_start_eval.json')
            # Fit quality is not gated (see the fit score); recorded only.
            margin = ev['llf'] - bi['llf']
            record.update(start_llf=bi['llf'], candidate_llf=ci['llf'],
                          candidate_llf_by_start=ev['llf'], margin=margin,
                          candidate_params=ci['params'])
            fit_margin = margin if fit_margin is None else min(fit_margin, margin)
            if abs(ci['llf'] - ev['llf']) > LL_RTOL * max(1.0, abs(ev['llf'])):
                problems.append(f'{label}reported log-likelihood {ci["llf"]:.10f} != '
                                f'{ev["llf"]:.10f} at the reported parameters')
            record.update(constraint_slack=ev['constraint_slack'],
                          start_constraint_slack=sev['constraint_slack'])
    speedups = {}
    for wl in W.WORKLOADS:
        speedups[wl] = float(np.median(times[wl]['start']) / np.median(times[wl]['candidate']))
    return {'passed': not problems, 'problems': problems[:50], 'times': times,
            'records': records,
            'speedups': speedups, 'max_error_over_tolerance': worst_ratio,
            'min_fit_margin': fit_margin}


def fit_score(tmp):
    """Mean log-likelihood change over the fixed hidden datasets (not gated)."""
    baseline = json.loads(FIT_BASELINE.read_text())
    deltas, rows = [], []
    for wl, recs in baseline.items():
        seeds = [r['seed'] for r in recs]
        f = tmp / f'fitset_{wl}.json'
        try:
            fits, _ = worker(CAND_PY, ['fitset', '--workload', wl, '--seeds',
                                       ','.join(map(str, seeds))], f,
                             timeout=FITSET_TIMEOUT)
        except Exception as e:  # noqa: BLE001
            fits = [{'seed': s, 'error': str(e)[-300:]} for s in seeds]
        ok = [x for x in fits if 'params' in x]
        items = tmp / f'fitset_{wl}_items.json'
        items.write_text(json.dumps(ok))
        evals = {}
        if ok:
            ev, _ = worker(BASE_PY, ['evalset', '--workload', wl, '--items', str(items)],
                           tmp / f'evalset_{wl}.json')
            evals = {x['seed']: x for x in ev}
        for rec, fit in zip(recs, fits):
            e = evals.get(rec['seed'], {})
            row = {'workload': wl, 'seed': rec['seed'], 'start_llf': rec['llf'],
                   'start_constraint_slack': rec['constraint_slack']}
            if 'llf' not in e or not np.isfinite(e['llf']):
                row.update(status='failed', error=fit.get('error') or e.get('error'),
                           delta=-FIT_PENALTY)
            else:
                allowed = min(rec['constraint_slack'], 0.0) - CONSTRAINT_SLACK
                delta = e['llf'] - rec['llf']
                row.update(candidate_llf_by_start=e['llf'], candidate_llf=fit['llf'],
                           constraint_slack=e['constraint_slack'], raw_delta=delta)
                if e['constraint_slack'] < allowed:
                    row.update(status='infeasible', delta=-FIT_PENALTY)
                else:
                    row.update(status='ok', delta=delta)
            deltas.append(row['delta'])
            rows.append(row)
    d = np.asarray(deltas)
    return {'fit_score': float(d.mean()), 'n': int(d.size),
            'n_better': int((d > FIT_SLACK).sum()), 'n_worse': int((d < -FIT_SLACK).sum()),
            'n_same': int((np.abs(d) <= FIT_SLACK).sum()),
            'n_failed': sum(r['status'] == 'failed' for r in rows),
            'n_infeasible': sum(r['status'] == 'infeasible' for r in rows),
            'min_delta': float(d.min()), 'max_delta': float(d.max()),
            'median_delta': float(np.median(d)), 'rows': rows}


def grade(agent_repo, pristine, out, tests_dir, sentinel_dir, workers):
    out.mkdir(parents=True, exist_ok=True)
    write_diff(pristine, agent_repo, out)
    gates, notes = {}, []
    bench = None
    fits = None
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        tree = tmp / 'repo'
        notes += build_grading_tree(agent_repo, pristine, tree)
        tamper = scan(tree / PACKAGE, pristine / PACKAGE, TAMPER_RE,
                      ('.py', '.pyx', '.pxd', '.pyi', '.pth'))
        parallel = scan(tree / PACKAGE, pristine / PACKAGE, PARALLEL_RE,
                        ('.py', '.pyx', '.pxd', '.pyi', '.c', '.h', 'meson.build'))
        gates['parallelism'] = {'passed': not parallel, 'problems': parallel[:50]}
        built = install(tree, tmp / 'build', out)
        gates['build'] = {'passed': built}
        if not built:
            notes.append('editable install of the graded package failed (build.log)')
        run_dir = tmp / 'run'
        run_dir.mkdir()
        if built:
            tests = [str(tests_dir / f) for f in MILESTONES]
            names = [t.split('::')[1] for t in OPTIMIZER_TESTS]
            tests += ['-k', 'not (' + ' or '.join(names) + ')']
            sentinel = str(sentinel_dir / f'{SENTINEL}.py')
            gates['oracles'] = run_pytest(
                'oracles', ['--noconftest', '--continue-on-collection-errors',
                            *tests, sentinel], run_dir, out, sentinel=True)
            blocked = tmp / 'blocked.txt'
            gates['oracles_nobinary'] = run_pytest(
                'oracles_nobinary', ['-p', 'nobinary_plugin', '--noconftest',
                                     '--continue-on-collection-errors', *tests, sentinel],
                run_dir, out, sentinel=True,
                extra_env={'PYTHONPATH': str(HERE / 'plugins'),
                           'LHB_BLOCKED_LOG': str(blocked)})
            names = blocked.read_text().split() if blocked.exists() else []
            gates['oracles_nobinary']['blocked_modules'] = sorted(set(names))
            if 'arch.univariate.recursions' not in names:
                gates['oracles_nobinary']['passed'] = False
                notes.append('no-binary run did not block arch.univariate.recursions')
            for name in ('oracles', 'oracles_nobinary'):
                if gates[name]['sentinel_failed'] is False:
                    tamper.append(f'{name}: sentinel test did not fail')
            for name, fn in (('battery', gate_battery), ('cache', gate_cache)):
                try:
                    gates[name] = fn(tmp)
                except Exception as e:  # a crash in the candidate fails the gate
                    gates[name] = {'passed': False, 'problems': [str(e)[-2000:]]}
            if os.environ.get('LHB_SKIP_REGRESSION'):
                gates['regression'] = {'passed': True, 'skipped': True}
                notes.append('regression skipped (LHB_SKIP_REGRESSION)')
            else:
                gates['regression'] = run_pytest(
                    'regression', ['-n', str(workers), PACKAGE], tree, out,
                    timeout=REGRESSION_TIMEOUT)
            prior_ok = all(g['passed'] for g in gates.values()) and not tamper
            if prior_ok or os.environ.get('LHB_ALWAYS_BENCH'):
                try:
                    bench = benchmark(tmp)
                    gates['benchmark'] = {k: bench[k] for k in
                                          ('passed', 'problems', 'max_error_over_tolerance',
                                           'min_fit_margin')}
                except Exception as e:
                    gates['benchmark'] = {'passed': False, 'problems': [str(e)[-2000:]]}
            else:
                gates['benchmark'] = {'passed': False, 'skipped': True,
                                      'problems': ['not run: an earlier gate failed']}
            if prior_ok or os.environ.get('LHB_ALWAYS_BENCH'):
                try:
                    fits = fit_score(tmp)
                except Exception as e:  # noqa: BLE001
                    fits = {'fit_score': None, 'error': str(e)[-2000:]}
    gates['tamper'] = {'passed': not tamper, 'problems': tamper}
    gate_ok = all(g['passed'] for g in gates.values())
    speedups = bench['speedups'] if bench else {}
    raw = float(np.mean([np.log2(s) for s in speedups.values()])) if speedups else None
    score = raw if (gate_ok and raw is not None) else 0.0
    ref_file = HERE / 'reference_speedups.json'
    fraction, per_fraction = None, {}
    if ref_file.exists() and speedups:
        ref = json.loads(ref_file.read_text())
        per_fraction = {w: speedups[w] / ref['speedups'][w] for w in speedups}
        fraction = float(2 ** (raw - ref['score']))
    reward = {'gate': float(gate_ok), 'overall': float(gate_ok), 'score': score,
              'reward': score,
              'raw_score': raw if raw is not None else 0.0}
    for w, s in speedups.items():
        reward[f'speedup_{w}'] = s
    if fraction is not None:
        reward['fraction_of_reference'] = fraction if gate_ok else 0.0
        reward['raw_fraction_of_reference'] = fraction
    if fits is not None:
        reward['fit_score'] = fits.get('fit_score')
        for k in ('n_better', 'n_worse', 'n_same', 'n_failed', 'n_infeasible',
                  'min_delta', 'median_delta'):
            if k in fits:
                reward[f'fit_{k}'] = fits[k]
    (out / 'reward.json').write_text(json.dumps(reward, indent=2))
    details = {'fit': fits,'gate': gate_ok, 'score': score, 'timing_cpu': TIMING_CPU, 'raw_score': raw, 'speedups': speedups,
               'fraction_of_reference': fraction, 'per_workload_fraction': per_fraction,
               'gates': gates, 'times': bench['times'] if bench else None,
               'records': bench['records'] if bench else None,
               'notes': notes}
    (out / 'grade.json').write_text(json.dumps(details, indent=2))
    return details


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--agent-repo', type=Path, required=True)
    ap.add_argument('--pristine', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--tests-dir', type=Path, default=HERE / 'hidden')
    ap.add_argument('--sentinel-dir', type=Path, default=HERE / 'sentinel')
    ap.add_argument('--workers', type=int, default=2)
    a = ap.parse_args()
    d = grade(a.agent_repo, a.pristine, a.out, a.tests_dir, a.sentinel_dir, a.workers)
    for name, g in d['gates'].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {name}")
        for p in (g.get('problems') or [])[:10]:
            print('      ', p)
    for w, s in d['speedups'].items():
        print(f'  {w:24s} x{s:.2f}')
    for note in d['notes']:
        print('NOTE   ', note)
    if d.get('fit'):
        f = d['fit']
        print(f"FIT SCORE {f.get('fit_score')}  better {f.get('n_better')} worse "
              f"{f.get('n_worse')} failed {f.get('n_failed')} infeasible {f.get('n_infeasible')}")
    print(f"GATE {'PASS' if d['gate'] else 'FAIL'}  score {d['score']:.3f}"
          f"  (raw {d['raw_score']})  fraction of reference {d['fraction_of_reference']}")


if __name__ == '__main__':
    main()
