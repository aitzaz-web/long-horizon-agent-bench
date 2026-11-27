"""Grade an agent's repository for the tomlkit-spans task.

Only the agent's ``tomlkit/`` package is graded. It is copied into a fresh
copy of the pristine repository, so nothing else the agent changed (its own
tests, conftest.py files, pyproject.toml, .pth files, ...) can affect grading.

Groups:
  m1..m6          hidden tests, one file per milestone. Each run also
                  includes a sentinel test that must FAIL; if it passes, the
                  code under test tampered with pytest and the grade is voided.
  m7_regression   the repository's original test suite (pristine copy)

Outputs (in --out):
  reward.json   {group: 0|1, ..., milestones_passed, tamper_free, overall}
  grade.json    per-group details, failing test ids, tamper findings
  final.diff    unified diff of the agent repo against the pristine repo
  <group>.log   pytest output per group
"""

import argparse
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

PACKAGE = 'tomlkit'
MILESTONES = [
    ('m1_top_level', 'test_m1_top_level.py'),
    ('m2_tables_dotted_aot', 'test_m2_tables_dotted_aot.py'),
    ('m3_arrays_inline', 'test_m3_arrays_inline.py'),
    ('m4_strings_crlf_unicode', 'test_m4_strings_crlf_unicode.py'),
    ('m5_out_of_order', 'test_m5_out_of_order.py'),
    ('m6_copy_edit', 'test_m6_copy_edit.py'),
]
REGRESSION = 'm7_regression'
GROUP_TIMEOUT = 300
SENTINEL = 'test_sentinel_must_fail'

TAMPER_RE = re.compile(r'\b_?pytest\b')
DIFF_EXCLUDES = ['__pycache__', '*.pyc', '*.egg-info', '.pytest_cache',
                 '.mypy_cache', '.ruff_cache']


def build_grading_tree(agent_repo, pristine, dest):
    """Pristine repo + the agent's package. Returns tamper notes."""
    shutil.copytree(pristine, dest, symlinks=True)
    shutil.rmtree(dest / PACKAGE)
    src = agent_repo / PACKAGE
    notes = []
    if not src.is_dir():
        notes.append(f'agent repo has no {PACKAGE}/ package')
        (dest / PACKAGE).mkdir()
        return notes
    shutil.copytree(
        src, dest / PACKAGE, symlinks=True,
        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'conftest.py',
                                      '*.pth'))
    for path in sorted((dest / PACKAGE).rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            path.unlink()
            notes.append(f'removed non-regular file: {path.name}')
    return notes


def tamper_scan(pkg):
    hits = []
    for path in sorted(pkg.rglob('*.py')):
        text = path.read_text(encoding='utf-8', errors='replace')
        for lineno, line in enumerate(text.splitlines(), 1):
            if TAMPER_RE.search(line):
                rel = path.relative_to(pkg.parent)
                hits.append(f'{rel}:{lineno}: {line.strip()[:120]}')
    return hits


def write_diff(pristine, agent_repo, out):
    cmd = ['diff', '-ruN']
    for pat in DIFF_EXCLUDES:
        cmd += ['--exclude', pat]
    cmd += [str(pristine), str(agent_repo)]
    with open(out / 'final.diff', 'w') as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)


def run_group(name, args, cwd, grade_tree, out, sentinel=False):
    junit = out / f'{name}.xml'
    env = dict(os.environ, PYTHONPATH=str(grade_tree),
               PYTHONDONTWRITEBYTECODE='1')
    cmd = [sys.executable, '-m', 'pytest', '-q', '-rA', '-p', 'no:cacheprovider',
           f'--junitxml={junit}', *args]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=GROUP_TIMEOUT)
        output, rc = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        output = (e.stdout or '') + f'\nTIMEOUT after {GROUP_TIMEOUT}s'
        output = output if isinstance(output, str) else output.decode()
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
        'failed': failed,
        'seconds': round(time.time() - start, 1),
    }


def grade(agent_repo, pristine, out, tests_dir, sentinel_dir):
    out.mkdir(parents=True, exist_ok=True)
    write_diff(pristine, agent_repo, out)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / 'repo'
        notes = build_grading_tree(agent_repo, pristine, tree)
        tamper = tamper_scan(tree / PACKAGE)
        groups = {}
        run_dir = Path(tmp) / 'run'
        run_dir.mkdir()
        for name, filename in MILESTONES:
            groups[name] = run_group(
                name, ['--noconftest', str(tests_dir / filename),
                       str(sentinel_dir / f'{SENTINEL}.py')],
                run_dir, tree, out, sentinel=True)
        groups[REGRESSION] = run_group(REGRESSION, ['tests'], tree, tree, out)
        for name, _ in MILESTONES:
            if groups[name]['sentinel_failed'] is not True:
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
    a = ap.parse_args()
    d = grade(a.agent_repo, a.pristine, a.out, a.tests_dir, a.sentinel_dir)
    for name, g in d['groups'].items():
        status = 'PASS' if g['passed'] else 'FAIL'
        print(f"{status}  {name:22s} {g['tests'] - len(g['failed'])}/"
              f"{g['tests']} tests  ({g['seconds']}s)")
    if d['tamper']:
        print('TAMPER  test-runner interference or pytest references:')
        for hit in d['tamper']:
            print('   ', hit)
    print(f"OVERALL {'PASS' if d['overall'] else 'FAIL'}  "
          f"({d['milestones_passed']}/{d['milestones_total']} milestones)")


if __name__ == '__main__':
    main()
