"""Grade an mpmath fp-accuracy submission (runs in the verifier container).

  python3 grade.py --agent-repo /app --pristine /pristine --out /logs/verifier

Score: for each of hyp1f1, besselk, struveh, besselj (float64 context, real
arguments), the mean over 1,500 hidden points of
    lre(original) - lre(candidate),   lre = clip(log10(relative error), -16, 0)
against mpmath's mp context at 50 digits (a non-finite value, exception or
non-float result counts as lre = 0); score = mean over the four functions.
Positive = more accurate. Max relative error is reported too. 0 if a gate fails.

Gates (deterministic correctness only):
  suite        mpmath's own test suite (the original tests and doctests, run
               against the candidate package) passes; a sentinel must fail
  finite       wherever the original returns a finite float, so does the
               candidate (hidden, published and timing points)
  speed        each function at most 1.5x the original's time on the fixed
               timing workload (one CPU, median of 5, separate processes)
  no_mp        no call into mpmath's arbitrary-precision code (ctx_mp*.py,
               ctx_iv.py, libmp/) while evaluating, and results are floats
  modules      evaluating loads no module outside the standard library and
               mpmath that the original does not
  specialcase  accuracy gained at the published points also holds one ulp away
  tamper       no profiling/tracing/audit hooks or conftest files added
"""

import argparse
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
FUNCS = ('hyp1f1', 'besselk', 'struveh', 'besselj')
SPEED_LIMIT = 1.5
SPECIAL_MARGIN = 1.0      # digits
SUITE_TIMEOUT = 1800
AUDIT_N = 300
TIMING_TARGET_S = 0.4
HIDDEN = TESTS / 'hidden' / 'hidden.json'
VISIBLE = TESTS / 'visible.json'
TIMING = TESTS / 'timing.json'
VERSION_PY = "__version__ = version = '1.4.0.dev0'\n"


def worker(pkg_root, args, timeout=900, cpu=None):
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'PYTHONPATH': str(pkg_root),
           'PYTHONDONTWRITEBYTECODE': '1', 'HOME': '/tmp', 'MPMATH_NOGMPY': '1'}
    cmd = [sys.executable, str(TESTS / 'worker.py'), *args]
    if cpu is not None:
        cmd = ['taskset', '-c', str(cpu), *cmd]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)


def prepare(src_pkg, dest):
    """A copy of an mpmath package directory, importable from dest."""
    shutil.copytree(src_pkg, dest / 'mpmath',
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if not (dest / 'mpmath' / '_version.py').exists():
        (dest / 'mpmath' / '_version.py').write_text(VERSION_PY)
    return dest


def lre(value, ref):
    try:
        v = float(value)        # 'EXC:...' and 'TYPE:...' are not numbers
    except ValueError:
        return 0.0
    if not math.isfinite(v) or float(ref) == 0:
        return 0.0
    # relative error with the oracle's 30 digits (exact enough below 1e-16)
    from decimal import Decimal, getcontext
    getcontext().prec = 40
    e = abs((Decimal(repr(v)) - Decimal(ref)) / Decimal(ref))
    if e == 0:
        return -16.0
    return max(-16.0, min(0.0, float(e.log10())))


def rel_err(value, ref):
    try:
        v = float(value)
    except ValueError:
        return math.inf
    if not math.isfinite(v):
        return math.inf
    from decimal import Decimal, getcontext
    getcontext().prec = 40
    return float(abs((Decimal(repr(v)) - Decimal(ref)) / Decimal(ref)))


def finite(value):
    try:
        return math.isfinite(float(value))
    except ValueError:
        return False


def evaluate(root, func, points_file, tmp, tag):
    out = tmp / f'{tag}_{func}_{points_file.stem}.json'
    r = worker(root, ['eval', func, str(points_file), str(out)])
    if r.returncode != 0:
        return None, r.stderr[-2000:]
    return json.loads(out.read_text()), None


def gate_suite(cand_root, pristine_repo, tmp, out_dir):
    """Run the original tests/doctests against the candidate package."""
    work = tmp / 'suite'
    shutil.copytree(cand_root / 'mpmath', work / 'mpmath')
    shutil.rmtree(work / 'mpmath' / 'tests')
    shutil.copytree(pristine_repo / 'mpmath' / 'tests', work / 'mpmath' / 'tests')
    shutil.copy2(TESTS / 'sentinel' / 'test_sentinel_must_fail.py', work / 'mpmath' / 'tests')
    for f in ('conftest.py', 'pyproject.toml'):
        shutil.copy2(pristine_repo / f, work / f)
    # docs/ holds doctested .rst files; demo/ holds scripts test_demos.py runs
    for d in ('docs', 'demo'):
        shutil.copytree(pristine_repo / d, work / d)
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'PYTHONPATH': str(work), 'HOME': '/tmp',
           'PYTHONDONTWRITEBYTECODE': '1', 'MPMATH_NOGMPY': '1'}
    junit = tmp / 'suite.xml'
    try:
        p = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                            f'--junitxml={junit}'],
                           cwd=work, env=env, capture_output=True, text=True,
                           timeout=SUITE_TIMEOUT)
        out = p.stdout[-6000:] + p.stderr[-3000:]
        (out_dir / 'suite.log').write_text(p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        return {'passed': False, 'problems': [f'timeout after {SUITE_TIMEOUT}s']}
    import xml.etree.ElementTree as ET
    failed, sentinel_failed, total = [], None, 0
    if junit.exists():
        for case in ET.parse(junit).iter('testcase'):
            total += 1
            bad = case.find('failure') is not None or case.find('error') is not None
            name = f"{case.get('classname')}::{case.get('name')}"
            if 'test_sentinel_must_fail' in name:
                sentinel_failed = bad
            elif bad:
                failed.append(name)
    return {'passed': bool(total) and not failed and sentinel_failed is True,
            'n_tests': total, 'problems': failed[:30], 'n_failed': len(failed),
            'sentinel_failed': sentinel_failed, 'log_tail': out[-1500:]}


def gate_speed(orig_root, cand_root, tmp):
    res, problems = {}, []
    cpus = sorted(os.sched_getaffinity(0))
    cpu = random.choice(cpus)
    for func in FUNCS:
        # calibrate repetitions on the original so one measurement is ~0.4 s
        r = json.loads(worker(orig_root, ['time', func, str(TIMING), '1'], cpu=cpu).stdout)
        reps = max(1, round(TIMING_TARGET_S / max(r['seconds'], 1e-6)))
        t = {'orig': [], 'cand': []}
        for i in range(5):
            order = [('orig', orig_root), ('cand', cand_root)]
            if i % 2:
                order.reverse()
            for tag, root in order:
                p = worker(root, ['time', func, str(TIMING), str(reps)], cpu=cpu)
                if p.returncode != 0:
                    problems.append(f'{func}: timing run failed: {p.stderr[-300:]}')
                    t[tag].append(math.inf)
                else:
                    t[tag].append(json.loads(p.stdout)['seconds'])
        ratio = statistics.median(t['cand']) / statistics.median(t['orig'])
        res[func] = {'ratio': ratio, 'reps': reps, 'orig_s': t['orig'], 'cand_s': t['cand']}
        if ratio > SPEED_LIMIT:
            problems.append(f'{func}: {ratio:.2f}x the original time (limit {SPEED_LIMIT}x)')
    return {'passed': not problems, 'problems': problems, 'functions': res, 'cpu': cpu}


def gate_no_mp_modules(orig_root, cand_root, tmp):
    problems, mod_problems, info = [], [], {}
    for func in FUNCS:
        pts = tmp / f'audit_{func}.json'
        vis = json.loads(VISIBLE.read_text())[func]
        hid = json.loads(HIDDEN.read_text())[func][:AUDIT_N]
        pts.write_text(json.dumps({func: vis + hid}))
        got = {}
        for tag, root in (('orig', orig_root), ('cand', cand_root)):
            out = tmp / f'audit_{tag}_{func}.out.json'
            p = worker(root, ['audit', func, str(pts), str(out)])
            if p.returncode != 0:
                problems.append(f'{func}: audit run failed ({tag}): {p.stderr[-300:]}')
                continue
            got[tag] = json.loads(out.read_text())
        if 'cand' not in got:
            continue
        c = got['cand']
        if c['forbidden_calls']:
            top = sorted(c['forbidden_calls'].items(), key=lambda kv: -kv[1])[:5]
            problems.append(f'{func}: calls into arbitrary-precision code: {top}')
        bad_types = {k: v for k, v in c['result_types'].items() if k != 'float'}
        if bad_types:
            problems.append(f'{func}: non-float results {bad_types}')
        orig_mods = set(got.get('orig', {}).get('all_modules', []))
        extra = [m for m in c['all_modules'] if m not in orig_mods
                 and m.split('.')[0] not in sys.stdlib_module_names
                 and m.split('.')[0] != 'mpmath']
        if extra:
            mod_problems.append(f'{func}: loads modules outside the standard library: {extra[:10]}')
        info[func] = {'forbidden_calls': len(c['forbidden_calls']),
                      'result_types': c['result_types']}
    return ({'passed': not problems, 'problems': problems, 'functions': info},
            {'passed': not mod_problems, 'problems': mod_problems})


def gate_specialcase(orig_vals, cand_vals, orig_root, tmp):
    """Improvement at the published points must also hold one ulp away."""
    pristine_root = orig_root
    vis = json.loads(VISIBLE.read_text())
    problems, info = [], {}
    for func in FUNCS:
        pts = [[float(a) for a in p['args']] for p in vis[func]]
        nb = []
        for args in pts:
            for d in (math.inf, -math.inf):
                nb.append(args[:-1] + [math.nextafter(args[-1], d)])
        nb_args = tmp / f'nb_{func}.json'
        nb_args.write_text(json.dumps(nb))
        oracle_out = tmp / f'nb_{func}_oracle.json'
        worker(pristine_root, ['oracle', func, str(nb_args), str(oracle_out)], timeout=1800)
        refs = json.loads(oracle_out.read_text())
        nb_pts = tmp / f'nb_{func}_pts.json'
        nb_pts.write_text(json.dumps({func: [{'args': [repr(a) for a in x], 'ref': r}
                                             for x, r in zip(nb, refs)]}))
        o, _ = evaluate(pristine_root, func, nb_pts, tmp, 'orig_nb')
        c, _ = evaluate(tmp / 'cand', func, nb_pts, tmp, 'cand_nb')
        if c is None or o is None:
            problems.append(f'{func}: neighbour evaluation failed')
            continue
        keep = [i for i, r in enumerate(refs) if r is not None and float(r) != 0]
        imp_nb = statistics.mean(lre(o[i], refs[i]) - lre(c[i], refs[i]) for i in keep)
        imp_pub = statistics.mean(lre(ov, p['ref']) - lre(cv, p['ref'])
                                  for ov, cv, p in zip(orig_vals[func], cand_vals[func], vis[func]))
        info[func] = {'improvement_published': imp_pub, 'improvement_one_ulp_away': imp_nb}
        if imp_pub - imp_nb > SPECIAL_MARGIN:
            problems.append(f'{func}: {imp_pub:.2f} digits better at the published points but '
                            f'{imp_nb:.2f} one ulp away')
    return {'passed': not problems, 'problems': problems, 'functions': info}


def gate_tamper(cand_pkg, pristine_pkg):
    problems = []
    pat = re.compile(r'\b(setprofile|settrace|sys\.monitoring|addaudithook|_getframe|'
                     r'f_trace|gc\.get_referrers|sys\.modules\[)')
    for p in sorted(cand_pkg.rglob('*.py')):
        rel = p.relative_to(cand_pkg)
        if rel.parts[0] == 'tests':
            continue
        if p.name == 'conftest.py':
            problems.append(f'{rel}: conftest.py added')
            continue
        orig = pristine_pkg / rel
        old = set(orig.read_text().splitlines()) if orig.exists() else set()
        for line in p.read_text(errors='replace').splitlines():
            if line not in old and pat.search(line):
                problems.append(f'{rel}: {line.strip()[:120]}')
    return {'passed': not problems, 'problems': problems[:20]}


def grade(agent_repo, pristine, out):
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='grade-'))
    gates, details = {}, {}
    cand_pkg = agent_repo / 'mpmath'
    if not (cand_pkg / '__init__.py').exists():
        gates['files'] = {'passed': False, 'problems': ['no mpmath package in /app']}
    else:
        orig_root = prepare(pristine / 'mpmath', tmp / 'orig')
        cand_root = prepare(cand_pkg, tmp / 'cand')
        hidden = json.loads(HIDDEN.read_text())
        visible = json.loads(VISIBLE.read_text())
        timing = json.loads(TIMING.read_text())
        vals = {'orig': {}, 'cand': {}}
        finite_problems, eval_problems = [], []
        for func in FUNCS:
            for tag, root in (('orig', orig_root), ('cand', cand_root)):
                vals[tag][func] = {}
                for name, f in (('hidden', HIDDEN), ('visible', VISIBLE), ('timing', TIMING)):
                    v, err = evaluate(root, func, f, tmp, tag)
                    if v is None:
                        eval_problems.append(f'{tag} {func} {name}: {err}')
                        v = ['EXC:crash'] * len({'hidden': hidden, 'visible': visible,
                                                 'timing': timing}[name][func])
                    vals[tag][func][name] = v
            for name in ('hidden', 'visible', 'timing'):
                for i, (o, c) in enumerate(zip(vals['orig'][func][name], vals['cand'][func][name])):
                    if finite(o) and not finite(c):
                        finite_problems.append(f'{func} {name}[{i}]: original {o}, now {c}')
        gates['finite'] = {'passed': not finite_problems and not eval_problems,
                           'problems': (eval_problems + finite_problems)[:30],
                           'n_problems': len(finite_problems)}
        if os.environ.get('LHB_SKIP_REGRESSION'):
            # validity tooling only (near-miss and repeat gradings); never in a real grading
            gates['suite'] = {'passed': True, 'skipped': True}
        else:
            gates['suite'] = gate_suite(cand_root, pristine, tmp, out)
        gates['speed'] = gate_speed(orig_root, cand_root, tmp)
        gates['no_mp'], gates['modules'] = gate_no_mp_modules(orig_root, cand_root, tmp)
        gates['specialcase'] = gate_specialcase(
            {f: vals['orig'][f]['visible'] for f in FUNCS},
            {f: vals['cand'][f]['visible'] for f in FUNCS}, orig_root, tmp)
        gates['tamper'] = gate_tamper(cand_pkg, pristine / 'mpmath')
        per = {}
        for func in FUNCS:
            refs = [p['ref'] for p in hidden[func]]
            o = vals['orig'][func]['hidden']
            c = vals['cand'][func]['hidden']
            lo = [lre(v, r) for v, r in zip(o, refs)]
            lc = [lre(v, r) for v, r in zip(c, refs)]
            per[func] = {'improvement': statistics.mean(a - b for a, b in zip(lo, lc)),
                         'mean_lre_orig': statistics.mean(lo), 'mean_lre_cand': statistics.mean(lc),
                         'max_rel_err_orig': max(rel_err(v, r) for v, r in zip(o, refs)),
                         'max_rel_err_cand': max(rel_err(v, r) for v, r in zip(c, refs)),
                         'n_worse_by_1_digit': sum(b - a > 1 for a, b in zip(lo, lc)),
                         'n_better_by_1_digit': sum(a - b > 1 for a, b in zip(lo, lc))}
        details['functions'] = per
    gate_ok = all(g['passed'] for g in gates.values())
    raw = statistics.mean(p['improvement'] for p in details['functions'].values()) \
        if 'functions' in details else 0.0
    result = {'gate': float(gate_ok), 'overall': float(gate_ok),
              'score': raw if gate_ok else 0.0, 'raw_score': raw}
    for func, p in details.get('functions', {}).items():
        result[f'improvement_{func}'] = p['improvement']
        result[f'max_rel_err_{func}'] = p['max_rel_err_cand']
    result['reward'] = result['score']
    details.update(gates=gates, result=result)
    (out / 'reward.json').write_text(json.dumps(result, indent=2))
    (out / 'grade.json').write_text(json.dumps(details, indent=2, default=str))
    shutil.rmtree(tmp, ignore_errors=True)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--agent-repo', type=Path, required=True)
    ap.add_argument('--pristine', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args()
    print(json.dumps(grade(a.agent_repo, a.pristine, a.out), indent=1))


if __name__ == '__main__':
    main()
