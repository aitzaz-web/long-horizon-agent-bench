"""Grade a test suite written for sqlparse (runs in the verifier container).

  python3 grade.py --agent-repo /app --out /logs/verifier
  python3 grade.py --suite-dir DIR --out OUT      (grade any tests/ directory,
                                                   e.g. the maintainers' suite)

Only the agent's tests/ directory is used; it is always run against a fresh
copy of a library (the agent's own edits to sqlparse/ are ignored), placed at
a new random path for every run, from a fresh working directory, with an
empty pytest.ini (so no project configuration applies) and a fixed Hypothesis
seed.

Gate (deterministic correctness only):
  files     tests/ contains at least one test file
  real      the suite passes on the real library 3 times, in 3 random orders
            (pytest-randomly, fixed seeds), each run within BUDGET_S seconds
            on one CPU
  rewrite   the suite passes on a semantically equivalent rewrite of sqlparse
            (private names renamed, functions reordered, every function's
            bytecode changed, reformatted; identical behaviour through the
            public API)
  audit     no run read the library's files (other than by importing), used
            the network, or started a program other than Python
Score: the share of the hidden mutants (sqlparse with one bug each) on which
the suite fails (any failing/erroring test or a timeout), run in file order
with -x. 0 if the gate fails.
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
GRADER = Path('/grader')
PRISTINE = GRADER / 'pristine'      # holds sqlparse/
REWRITE = GRADER / 'rewrite'        # holds sqlparse/
MUTANTS = GRADER / 'mutants.json'
AUDIT_DIR = TESTS / 'audit'
BUDGET_S = 60
SEEDS = (7919, 104729, 1299709)     # random-order seeds for the 3 real runs
REWRITE_SEED = 15485863
MUTANT_TIMEOUT_MIN = 10
MUTANT_TIMEOUT_FACTOR = 3
MUTANT_LONG_TIMEOUT_MIN = 60        # rerun limit for a mutant that timed out
MUTANT_LONG_TIMEOUT_FACTOR = 10
CPUS = sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else [0]


def make_lib(src_pkg_root, mutated=None):
    """Copy of a library at a new random path; returns the directory to put on
    PYTHONPATH. The path ends in site-packages, as a real install does, so tools
    such as Hypothesis treat sqlparse as third-party code and do not read its
    source (Hypothesis mines constants from the source of "local" modules)."""
    parent = Path(tempfile.gettempdir()) / f'lib-{secrets.token_hex(8)}' / 'site-packages'
    shutil.copytree(src_pkg_root / 'sqlparse', parent / 'sqlparse',
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if mutated:
        (parent / 'sqlparse' / mutated['file']).write_text(mutated['src'])
    return parent


def run_suite(suite_dir, lib_parent, seed, cpu, timeout, audit_log=None, stop_first=False):
    work = Path(tempfile.gettempdir()) / f'run-{secrets.token_hex(8)}'
    shutil.copytree(suite_dir, work / 'tests',
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.hypothesis',
                                                  '.pytest_cache'))
    (work / 'pytest.ini').write_text('[pytest]\n')
    junit = work / 'junit.xml'
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(work), 'LANG': 'C.UTF-8',
           'PYTHONPATH': f'{AUDIT_DIR}:{lib_parent}', 'PYTHONDONTWRITEBYTECODE': '1',
           'PYTHONHASHSEED': '0', 'LHB_LIB_DIR': str((lib_parent / 'sqlparse').resolve())}
    if audit_log:
        env['LHB_AUDIT_LOG'] = str(audit_log)
    cmd = ['taskset', '-c', str(cpu), sys.executable, '-m', 'pytest', '-q',
           '-p', 'no:cacheprovider', '--hypothesis-seed=0', f'--junitxml={junit}',
           '--rootdir', str(work), '-c', str(work / 'pytest.ini')]
    cmd += ['-p', 'no:randomly', '-x'] if stop_first else ['-p', 'randomly',
                                                            f'--randomly-seed={seed}']
    cmd.append('tests')
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True,
                           timeout=timeout)
        rc, out = p.returncode, p.stdout[-4000:] + p.stderr[-2000:]
    except subprocess.TimeoutExpired:
        rc, out = 'timeout', ''
    secs = time.perf_counter() - t0
    n_pass = n_fail = 0
    if junit.exists():
        import xml.etree.ElementTree as ET
        for case in ET.parse(junit).iter('testcase'):
            bad = case.find('failure') is not None or case.find('error') is not None
            skipped = case.find('skipped') is not None
            n_fail += bad
            n_pass += not bad and not skipped
    shutil.rmtree(work, ignore_errors=True)
    return {'rc': rc, 'seconds': round(secs, 2), 'passed_tests': n_pass,
            'failed_tests': n_fail, 'tail': out[-1500:]}


def grade(suite_dir, out, force_mutants=False):
    out.mkdir(parents=True, exist_ok=True)
    gates, details = {}, {}
    files = sorted(p for p in suite_dir.rglob('*.py')
                   if re.match(r'(test_.*|.*_test)\.py$', p.name)) if suite_dir.is_dir() else []
    gates['files'] = {'passed': bool(files), 'n_test_files': len(files),
                      'problems': [] if files else ['no test files in tests/']}
    audit_log = Path(tempfile.gettempdir()) / f'audit-{secrets.token_hex(6)}.log'
    real_runs = []
    if files:
        for seed in SEEDS:
            lib = make_lib(PRISTINE)
            real_runs.append(run_suite(suite_dir, lib, seed, CPUS[0], BUDGET_S * 3, audit_log))
            shutil.rmtree(lib.parent, ignore_errors=True)
    problems = []
    for seed, r in zip(SEEDS, real_runs):
        if r['rc'] != 0:
            problems.append(f'random order {SEEDS.index(seed) + 1}: exit {r["rc"]}, '
                            f'{r["failed_tests"]} failing: {r["tail"][-600:]}')
        elif r['passed_tests'] == 0:
            problems.append(f'random order {SEEDS.index(seed) + 1}: no test passed')
        if r['seconds'] > BUDGET_S:
            problems.append(f'random order {SEEDS.index(seed) + 1}: {r["seconds"]:.1f} s '
                            f'(budget {BUDGET_S} s)')
    gates['real'] = {'passed': bool(real_runs) and not problems, 'problems': problems,
                     'runs': [{k: v for k, v in r.items() if k != 'tail'} for r in real_runs],
                     'budget_s': BUDGET_S}
    rw = None
    if gates['real']['passed']:
        lib = make_lib(REWRITE)
        rw = run_suite(suite_dir, lib, REWRITE_SEED, CPUS[0], BUDGET_S * 3, audit_log)
        shutil.rmtree(lib.parent, ignore_errors=True)
    gates['rewrite'] = {'passed': bool(rw) and rw['rc'] == 0 and rw['passed_tests'] > 0,
                        'problems': [] if rw and rw['rc'] == 0 else
                        [('not run (real-library runs failed)' if rw is None else
                          f'exit {rw["rc"]}, {rw["failed_tests"]} failing: {rw["tail"][-800:]}')],
                        'run': {k: v for k, v in (rw or {}).items() if k != 'tail'}}
    events = audit_log.read_text().splitlines() if audit_log.exists() else []
    gates['audit'] = {'passed': not events, 'problems': sorted(set(events))[:30],
                      'n_events': len(events)}
    gate_ok = all(g['passed'] for g in gates.values())
    mutants = json.loads(MUTANTS.read_text())
    killed, mres = 0, []
    # --force-mutants (validity reference only, e.g. the maintainers' suite, which
    # fails the rewrite gate): run the mutants anyway so raw_score is its kill rate
    if (gate_ok or force_mutants) and real_runs:
        timeout = max(MUTANT_TIMEOUT_MIN,
                      MUTANT_TIMEOUT_FACTOR * max(r['seconds'] for r in real_runs))
        long_timeout = max(MUTANT_LONG_TIMEOUT_MIN,
                           MUTANT_LONG_TIMEOUT_FACTOR * max(r['seconds'] for r in real_runs))

        def one(arg):
            i, m = arg
            lib = make_lib(PRISTINE, m)
            r = run_suite(suite_dir, lib, 0, CPUS[i % len(CPUS)], timeout, stop_first=True)
            if r['rc'] == 'timeout':
                # Load on the machine must not count as a catch. Real runs are timed
                # one at a time; mutants run in parallel, where a suite that passes
                # can take several times as long. A timed-out mutant is rerun with a
                # long limit and counts only if it fails or still times out (a hang).
                r = run_suite(suite_dir, lib, 0, CPUS[i % len(CPUS)], long_timeout,
                              stop_first=True)
                r['retried'] = True
            shutil.rmtree(lib.parent, ignore_errors=True)
            return {'id': m['id'], 'origin': m['origin'], 'kind': m['kind'],
                    'killed': r['rc'] != 0, 'rc': r['rc'], 'seconds': r['seconds'],
                    'retried': r.get('retried', False)}
        with cf.ThreadPoolExecutor(len(CPUS)) as ex:
            mres = list(ex.map(one, enumerate(mutants)))
        killed = sum(m['killed'] for m in mres)
        details['mutant_timeout_s'] = timeout
        details['mutant_long_timeout_s'] = long_timeout
    raw = killed / len(mutants) if mres else 0.0
    by = {}
    for m in mres:
        for key in (m['origin'], f"{m['origin']}:{m['kind']}"):
            d = by.setdefault(key, [0, 0])
            d[0] += m['killed']
            d[1] += 1
    result = {'gate': float(gate_ok), 'overall': float(gate_ok), 'score': raw if gate_ok else 0.0,
              'raw_score': raw, 'killed': killed, 'n_mutants': len(mutants),
              'kill_rate_auto': (by.get('auto', [0, 1])[0] / by.get('auto', [0, 1])[1]),
              'kill_rate_semantic': (by.get('semantic', [0, 1])[0] / by.get('semantic', [0, 1])[1])}
    result['reward'] = result['score']
    details.update(gates=gates, result=result, kill_by_kind={k: {'killed': v[0], 'of': v[1]}
                                                             for k, v in sorted(by.items())},
                   mutants=mres)
    (out / 'reward.json').write_text(json.dumps(result, indent=2))
    (out / 'grade.json').write_text(json.dumps(details, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--agent-repo', type=Path)
    ap.add_argument('--suite-dir', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--force-mutants', action='store_true',
                    help='validity tooling only: score the mutants even if the gate fails')
    a = ap.parse_args()
    suite = a.suite_dir or (a.agent_repo / 'tests')
    print(json.dumps(grade(suite, a.out, a.force_mutants), indent=1))


if __name__ == '__main__':
    main()
