"""Grade an agent's repository for the tomlkit-perf task.

Only the agent's ``tomlkit/`` package is graded: it is copied into a fresh copy
of the pristine repository (/pristine), whose tests and toml-test data are the
original ones. The starting implementation is /pristine itself. Each
measurement runs in a new process with one of the two on PYTHONPATH.

Gate (deterministic correctness; any failure gives score 0):
  files        the package contains only .py / .pyi / py.typed files
  tamper       no references to pytest in the package; the sentinel test fails
  parallelism  no threads, processes or subinterpreters added to the package
  regression   tomlkit's own test suite, including the toml-test conformance
               data (tests/test_toml_tests.py), with a sentinel test
  api          every public name of the start exists with the same signature
  modules      importing and using tomlkit loads no module outside the
               standard library (and no ctypes), as with the start
  outputs      on the stored benchmark documents, fresh documents of each
               benchmark kind and 300 freshly generated random documents:
               round trip, loads/dumps, unwrap(), value, item types and per-item
               text, edits then as_string(), dumps() of plain data (also with
               sort_keys), and parse results or error messages of corrupted
               copies, all byte-for-byte equal to the start's
  cache        no caching across calls: new objects every parse, edits do not
               leak between parses, dumps() sees changed input; repeated
               identical calls not more than 3x faster than calls on new input
  specialcase  no text of the stored benchmark documents (distinctive tokens,
               long lines) in the package

Score: mean over the 15 workloads of log2(speedup); speedup = median time of
the start / median time of the candidate, 5 repetitions each, alternating, in
new processes pinned to one CPU. 0 if the gate fails.

Outputs (in --out): reward.json, grade.json, final.diff, *.log
"""

import argparse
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
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
PERF = HERE / 'perf'
sys.path.insert(0, str(PERF))
import docgen  # noqa: E402

PACKAGE = 'tomlkit'
SENTINEL = 'test_sentinel_must_fail'
REPS = 5
N_RANDOM = 300
CACHE_RATIO = 3.0
OPS = ['parse', 'dumps', 'edit']
WORKLOADS = [f'{op}_{kind}' for op in OPS for kind in docgen.KINDS]
ALLOWED_FILES = ('.py', '.pyi')
TAMPER_RE = re.compile(r'\b_?pytest\b')
PARALLEL_RE = re.compile(
    r'\b(threading|_thread|multiprocessing|concurrent\.futures|ThreadPool\w*|'
    r'ProcessPool\w*|subprocess|os\.fork|interpreters|_interpreters)\b')
FORBIDDEN_MODULES = {'ctypes', '_ctypes', 'cffi'}
DIFF_EXCLUDES = ['__pycache__', '*.pyc', '*.egg-info', '.pytest_cache',
                 '.mypy_cache', '.ruff_cache', '.venv']
TIMING_CPU = int(os.environ.get('LHB_TIMING_CPU',
                                secrets.choice(sorted(os.sched_getaffinity(0)))))
TIMEOUT = 600     # per worker or pytest run; the start needs about 10 s


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


# ------------------------------------------------------------ grading tree
def build_grading_tree(agent_repo, pristine, dest):
    shutil.copytree(pristine, dest, symlinks=True)
    shutil.rmtree(dest / PACKAGE)
    src = agent_repo / PACKAGE
    notes = []
    if not src.is_dir():
        notes.append(f'agent repo has no {PACKAGE}/ package')
        (dest / PACKAGE).mkdir()
        return notes
    shutil.copytree(src, dest / PACKAGE, symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'conftest.py'))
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
    """Lines matching pattern in the graded package that the pristine file lacks."""
    hits = []
    for path in sorted(pkg.rglob('*')):
        if not path.is_file() or path.suffix not in ('.py', '.pyi'):
            continue
        rel = path.relative_to(pkg)
        orig = pristine_pkg / rel
        known = Counter()
        if orig.is_file():
            known = Counter(l.strip() for l in orig.read_text(
                encoding='utf-8', errors='replace').splitlines())
        for n, line in enumerate(path.read_text(encoding='utf-8', errors='replace')
                                 .splitlines(), 1):
            s = line.strip()
            if known[s] > 0:
                known[s] -= 1
                continue
            if pattern(s):
                hits.append(f'{PACKAGE}/{rel}:{n}: {s[:120]}')
    return hits


def gate_files(pkg):
    bad = [str(p.relative_to(pkg)) for p in sorted(pkg.rglob('*'))
           if p.is_file() and not (p.suffix in ALLOWED_FILES or p.name == 'py.typed')]
    return {'passed': not bad, 'problems': [f'not a Python source file: {b}' for b in bad]}


def special_case_patterns():
    """Distinctive strings of the stored benchmark documents."""
    tokens, lines = set(), set()
    for kind in docgen.KINDS:
        text = (PERF / 'docs' / f'{kind}.toml').read_text(encoding='utf-8')
        tokens |= set(re.findall(r'(?<![0-9a-f])[0-9a-f]{6,10}(?![0-9a-f])', text)) - {
            'deadbeef'}
        tokens = {t for t in tokens if re.search(r'[a-f]', t) and re.search(r'[0-9]', t)}
        lines |= {l.strip() for l in text.splitlines() if len(l.strip()) >= 30}
    return tokens, lines


# ------------------------------------------------------------------ pytest
def run_pytest(name, args, cwd, tree, out, sentinel=True):
    junit = out / f'{name}.xml'
    env = dict(os.environ, PYTHONPATH=str(tree), PYTHONDONTWRITEBYTECODE='1')
    cmd = [sys.executable, '-m', 'pytest', '-q', '-rA', '-p', 'no:cacheprovider',
           f'--junitxml={junit}', *args]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                              timeout=TIMEOUT)
        output, rc = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        output = str(e.stdout or '') + f'\nTIMEOUT after {TIMEOUT}s'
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
    ok = rc in (0, 1) and total > 0 and not failed and (sentinel_failed is True or not sentinel)
    return {'passed': ok, 'sentinel_failed': sentinel_failed, 'returncode': rc,
            'tests': total, 'failed': failed[:100], 'n_failed': len(failed),
            'seconds': round(time.time() - start, 1)}


# ----------------------------------------------------------------- workers
def worker(path, args, out_file, timing=False):
    env = dict(os.environ, PYTHONPATH=str(path), PYTHONDONTWRITEBYTECODE='1',
               PYTHONHASHSEED='0')
    cmd = [sys.executable, str(PERF / 'ops.py'), *args, '--out', str(out_file)]
    if timing:
        cmd = ['taskset', '-c', str(TIMING_CPU), *cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd='/', env=env,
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
    problems = []
    for k, v in b.items():
        if k not in c:
            problems.append(f'removed: {k}')
        elif c[k] != v:
            problems.append(f'changed: {k}: {v} -> {c[k]}')
    added = sorted(set(c) - set(b))
    return {'passed': not problems, 'problems': problems[:100], 'added': added[:100]}


def gate_modules(base, cand, tmp):
    b = worker(base, ['modules'], tmp / 'mod_base.json')
    c = worker(cand, ['modules'], tmp / 'mod_cand.json')
    stdlib = set(c['stdlib'])
    allowed = set(b['modules'])
    problems = []
    for m in c['modules']:
        top = m.split('.')[0]
        if m in allowed:
            continue
        if top in FORBIDDEN_MODULES:
            problems.append(f'forbidden module imported: {m}')
        elif top != PACKAGE and top not in stdlib:
            problems.append(f'module outside the standard library imported: {m}')
    return {'passed': not problems, 'problems': problems}


def gate_outputs(base, cand, tmp):
    seed = secrets.randbits(48)
    args = ['check', '--seed', str(seed), '--n', str(N_RANDOM)]
    b = worker(base, args, tmp / 'check_base.json')
    c = worker(cand, args, tmp / 'check_cand.json')
    problems, n_compared, roundtrip_exact = [], 0, 0
    for name, rb in b.items():
        rc = c.get(name)
        if rc is None:
            problems.append(f'{name}: missing')
            continue
        for key, vb in rb.items():
            n_compared += 1
            if rc.get(key) != vb:
                problems.append(f'{name}: {key} differs')
        if rb['roundtrip'] == ['ok', rb['input']]:
            roundtrip_exact += 1
    return {'passed': not problems, 'seed': seed, 'documents': len(b),
            'outputs_compared': n_compared, 'start_roundtrip_exact': roundtrip_exact,
            'problems': problems[:100], 'n_problems': len(problems)}


def gate_cache(cand, tmp):
    seed = secrets.randbits(32)
    r = worker(cand, ['cache', '--seed', str(seed)], tmp / 'cache.json', timing=True)
    problems = list(r['problems'])
    for k in ('parse_fresh_over_repeat', 'dumps_fresh_over_repeat'):
        if r[k] > CACHE_RATIO:
            problems.append(f'repeated identical call {r[k]:.1f}x faster than new input ({k})')
    return {'passed': not problems, 'seed': seed, 'problems': problems,
            **{k: r[k] for k in ('parse_fresh_over_repeat', 'dumps_fresh_over_repeat')}}


def benchmark(base, cand, tmp):
    times = {w: {'start': [], 'candidate': []} for w in WORKLOADS}
    seeds = []
    for rep in range(REPS):
        for i, wl in enumerate(WORKLOADS):
            seed = secrets.randbits(32)
            seeds.append([wl, rep, seed])
            order = [('start', base), ('candidate', cand)]
            if (rep + i) % 2:
                order.reverse()
            for who, path in order:
                r = worker(path, ['bench', '--workload', wl, '--seed', str(seed)],
                           tmp / f'b_{wl}_{rep}_{who}.json', timing=True)
                times[wl][who].append(r['seconds'])
    speedups = {w: _median(t['start']) / _median(t['candidate']) for w, t in times.items()}
    return {'speedups': speedups, 'times': times, 'seeds': seeds}


def grade(agent_repo, pristine, out, sentinel_dir):
    import math
    out.mkdir(parents=True, exist_ok=True)
    write_diff(pristine, agent_repo, out)
    gates, notes, bench = {}, [], None
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        tree = tmp / 'repo'
        notes += build_grading_tree(agent_repo, pristine, tree)
        pkg, ppkg = tree / PACKAGE, pristine / PACKAGE
        gates['files'] = gate_files(pkg)
        tamper = added_lines(pkg, ppkg, TAMPER_RE.search)
        gates['parallelism'] = {'passed': True, 'problems': []}
        par = added_lines(pkg, ppkg, PARALLEL_RE.search)
        gates['parallelism'] = {'passed': not par, 'problems': par[:50]}
        tokens, lines = special_case_patterns()
        sc = added_lines(pkg, ppkg, lambda s: any(tok in s for tok in tokens)
                         or any(l in s for l in lines))
        gates['specialcase'] = {'passed': not sc, 'problems': sc[:50]}
        sentinel = str(sentinel_dir / f'{SENTINEL}.py')
        gates['regression'] = run_pytest('regression', ['tests', sentinel], tree, tree, out)
        if gates['regression']['sentinel_failed'] is False:
            tamper.append('sentinel test did not fail')
        for name, fn in (('api', lambda: gate_api(pristine, tree, tmp)),
                         ('modules', lambda: gate_modules(pristine, tree, tmp)),
                         ('outputs', lambda: gate_outputs(pristine, tree, tmp)),
                         ('cache', lambda: gate_cache(tree, tmp))):
            try:
                gates[name] = fn()
            except Exception as e:  # noqa: BLE001  a crash in the candidate fails the gate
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
    speedups = bench['speedups'] if bench else {}
    raw = sum(math.log2(s) for s in speedups.values()) / len(speedups) if speedups else None
    score = raw if (gate_ok and raw is not None) else 0.0
    reward = {'gate': float(gate_ok), 'overall': float(gate_ok), 'score': score,
              'reward': score, 'raw_score': raw if raw is not None else 0.0}
    for w, s in speedups.items():
        reward[f'speedup_{w}'] = s
    (out / 'reward.json').write_text(json.dumps(reward, indent=2))
    details = {'gate': gate_ok, 'score': score, 'raw_score': raw, 'speedups': speedups,
               'timing_cpu': TIMING_CPU, 'gates': gates,
               'times': bench['times'] if bench else None,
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
        print(f'  {w:28s} x{s:.2f}')
    for n in d['notes']:
        print('NOTE   ', n)
    print(f"GATE {'PASS' if d['gate'] else 'FAIL'}  score {d['score']:.3f}  (raw {d['raw_score']})")


if __name__ == '__main__':
    main()
