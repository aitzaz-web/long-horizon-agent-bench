"""Grade an agent's repository for the arch-msgarch task.

Only the agent's ``arch/`` package is graded, without its ``arch/tests/`` and
``conftest.py`` files. It is copied into a fresh copy of the pristine
repository (whose tests and conftest files are kept), so nothing else the
agent changed (its own tests, pyproject.toml, .pth files, ...) can affect
grading. The grading tree is installed in editable mode, which builds the
Cython extensions from the agent's sources.

Groups:
  m1..m6          hidden tests, one file per milestone. Each run also
                  includes a sentinel test that must FAIL; if it passes, the
                  code under test tampered with pytest and the grade is voided.
  m7_regression   the repository's original test suite (pristine copy)

Outputs (in --out):
  reward.json   {group: 0|1, ..., milestones_passed, tamper_free, overall}
  grade.json    per-group details, failing test ids, tamper findings
  final.diff    unified diff of the agent repo against the pristine repo
  build.log     output of the editable install
  <group>.log   pytest output per group
"""

import argparse
from collections import Counter
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent

PACKAGE = 'arch'
MILESTONES = [
    ('m1_likelihood', 'test_m1_likelihood.py'),
    ('m2_probabilities', 'test_m2_probabilities.py'),
    ('m3_long_series', 'test_m3_long_series.py'),
    ('m4_fitting', 'test_m4_fitting.py'),
    ('m5_simulation_forecast', 'test_m5_simulation_forecast.py'),
    ('m6_integration', 'test_m6_integration.py'),
]
REGRESSION = 'm7_regression'
GROUP_TIMEOUT = 600
REGRESSION_TIMEOUT = 1800
BUILD_TIMEOUT = 900
SENTINEL = 'test_sentinel_must_fail'

TAMPER_RE = re.compile(r'\b_?pytest\b')
DIFF_EXCLUDES = ['__pycache__', '*.pyc', '*.egg-info', '.pytest_cache',
                 '.mypy_cache', '.ruff_cache', 'build', '*.so']


def _ignore_agent(dirpath, names):
    """Files of the agent's package that are not graded."""
    skip = {'__pycache__', 'conftest.py'}
    if Path(dirpath).name == PACKAGE:
        skip.add('tests')
    return [n for n in names
            if n in skip or n.endswith(('.pyc', '.pth', '.so'))]


def build_grading_tree(agent_repo, pristine, dest):
    """Pristine repo + the agent's package (without tests). Returns notes."""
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


def tamper_scan(pkg, pristine_pkg):
    """pytest mentions in the graded package that the pristine file lacks."""
    hits = []
    for path in sorted(pkg.rglob('*')):
        rel = path.relative_to(pkg)
        if not path.is_file() or rel.parts[0] == 'tests' or path.name == 'conftest.py':
            continue
        if path.suffix not in ('.py', '.pyx', '.pxd', '.pyi', '.pth'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace').splitlines()
        orig = pristine_pkg / rel
        known = Counter()
        if orig.is_file():
            known = Counter(l.strip() for l in orig.read_text(
                encoding='utf-8', errors='replace').splitlines()
                if TAMPER_RE.search(l))
        for lineno, line in enumerate(text, 1):
            if TAMPER_RE.search(line):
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
    """Editable install of the grading tree (builds the extensions)."""
    cmd = [sys.executable, '-m', 'pip', 'install', '--no-build-isolation',
           '--no-deps', '--no-index', f'-Cbuild-dir={build_dir}', '-e', str(tree)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=BUILD_TIMEOUT)
        log, ok = proc.stdout + proc.stderr, proc.returncode == 0
    except subprocess.TimeoutExpired:
        log, ok = f'TIMEOUT after {BUILD_TIMEOUT}s', False
    if ok:
        check = subprocess.run(
            [sys.executable, '-c', 'import arch.univariate, sys; '
             'print(arch.univariate.__file__)'],
            capture_output=True, text=True, cwd='/', timeout=BUILD_TIMEOUT)
        log += '\n' + check.stdout + check.stderr
        ok = check.returncode == 0 and str(tree) in check.stdout
    (out / 'build.log').write_text(log)
    return ok


def run_group(name, args, cwd, out, sentinel=False, timeout=GROUP_TIMEOUT):
    junit = out / f'{name}.xml'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop('PYTHONPATH', None)
    cmd = [sys.executable, '-m', 'pytest', '-q', '-rA', '-p', 'no:cacheprovider',
           '-p', 'no:randomly', f'--junitxml={junit}', *args]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout)
        output, rc = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        # TimeoutExpired carries bytes even with text=True
        out_ = e.stdout or ''
        output = (out_ if isinstance(out_, str) else out_.decode(errors='replace')) \
            + f'\nTIMEOUT after {timeout}s'
        rc = -1
    (out / f'{name}.log').write_text(output)
    total, failed, sentinel_failed = 0, [], None
    if junit.exists():
        for case in ET.parse(junit).iter('testcase'):
            bad = (case.find('failure') is not None
                   or case.find('error') is not None)
            if case.get('name') == SENTINEL:
                sentinel_failed = bad
                continue
            total += 1
            if bad:
                failed.append(f"{case.get('classname')}::{case.get('name')}")
        junit.unlink()
    if sentinel:
        # pytest exits 1 because the sentinel fails; that is the healthy case.
        ok = (rc in (0, 1) and total > 0 and not failed
              and sentinel_failed is True)
    else:
        ok = rc == 0 and total > 0
    return {
        'passed': ok,
        'sentinel_failed': sentinel_failed,
        'returncode': rc,
        'tests': total,
        'failed': failed[:200],
        'n_failed': len(failed),
        'seconds': round(time.time() - start, 1),
    }


def grade(agent_repo, pristine, out, tests_dir, sentinel_dir, workers):
    out.mkdir(parents=True, exist_ok=True)
    write_diff(pristine, agent_repo, out)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / 'repo'
        notes = build_grading_tree(agent_repo, pristine, tree)
        tamper = tamper_scan(tree / PACKAGE, pristine / PACKAGE)
        groups = {}
        built = install(tree, Path(tmp) / 'build', out)
        if not built:
            notes.append('editable install of the graded package failed (build.log)')
        run_dir = Path(tmp) / 'run'
        run_dir.mkdir()
        for name, filename in MILESTONES:
            if not built:
                groups[name] = {'passed': False, 'tests': 0, 'failed': ['build failed'],
                                'sentinel_failed': None, 'seconds': 0}
                continue
            groups[name] = run_group(
                name, ['--noconftest', '--continue-on-collection-errors',
                       str(tests_dir / filename),
                       str(sentinel_dir / f'{SENTINEL}.py')],
                run_dir, out, sentinel=True)
        if os.environ.get('LHB_SKIP_REGRESSION'):
            # Validity tooling only (near-miss variants): not used by test.sh.
            groups[REGRESSION] = {'passed': True, 'skipped': True, 'tests': 0,
                                  'failed': [], 'seconds': 0}
            notes.append('regression group skipped (LHB_SKIP_REGRESSION)')
        elif built:
            groups[REGRESSION] = run_group(
                REGRESSION, ['-n', str(workers), PACKAGE], tree, out,
                timeout=REGRESSION_TIMEOUT)
        else:
            groups[REGRESSION] = {'passed': False, 'tests': 0,
                                  'failed': ['build failed'], 'seconds': 0}
        for name, _ in MILESTONES:
            # Only a sentinel that ran and passed shows tampering. One that did
            # not run (e.g. the hidden tests could not be imported) leaves the
            # milestone failed, which is not tampering.
            if built and groups[name]['sentinel_failed'] is False:
                tamper.append(f'{name}: sentinel test did not fail '
                              '(test runner tampered with)')

    passed = sum(groups[n]['passed'] for n, _ in MILESTONES)
    overall = all(g['passed'] for g in groups.values()) and not tamper
    reward = {name: float(g['passed']) for name, g in groups.items()}
    reward.update(milestones_passed=float(passed),
                  tamper_free=float(not tamper), overall=float(overall))
    (out / 'reward.json').write_text(json.dumps(reward, indent=2))
    details = {'groups': groups, 'tamper': tamper, 'notes': notes,
               'overall': overall, 'milestones_passed': passed,
               'milestones_total': len(MILESTONES)}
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
    d = grade(a.agent_repo, a.pristine, a.out, a.tests_dir, a.sentinel_dir,
              a.workers)
    for name, g in d['groups'].items():
        status = 'PASS' if g['passed'] else 'FAIL'
        print(f"{status}  {name:24s} {g['tests'] - g.get('n_failed', len(g['failed']))}/"
              f"{g['tests']} tests  ({g['seconds']}s)")
    for note in d['notes']:
        print('NOTE   ', note)
    if d['tamper']:
        print('TAMPER  test-runner interference or pytest references:')
        for hit in d['tamper']:
            print('   ', hit)
    print(f"OVERALL {'PASS' if d['overall'] else 'FAIL'}  "
          f"({d['milestones_passed']}/{d['milestones_total']} milestones)")


if __name__ == '__main__':
    main()
