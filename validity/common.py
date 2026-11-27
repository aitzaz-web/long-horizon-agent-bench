"""Shared helpers for validity tooling.

Contract a task must satisfy (true for any Harbor task in this repo):
  - environment/Dockerfile builds the agent image; the repo lives at /app
  - solution/solve.sh turns /app into the reference solution
  - tests/Dockerfile builds a verifier image whose tests/test.sh reads /app and
    writes /logs/verifier/reward.json (with an "overall" key)
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

ROOT = Path(__file__).resolve().parent.parent


def sh(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def image_tags(task):
    name = Path(task).resolve().name
    return f'lhb/{name}-env', f'lhb/{name}-verifier'


def build_images(task):
    task = Path(task).resolve()
    env_tag, ver_tag = image_tags(task)
    sh(['docker', 'build', '-q', '-t', env_tag, str(task / 'environment')])
    sh(['docker', 'build', '-q', '-t', ver_tag, str(task / 'tests')])
    return env_tag, ver_tag


def export_repo(task, dest, with_solution):
    """Export /app from the env image, optionally after running solve.sh."""
    task = Path(task).resolve()
    env_tag, _ = image_tags(task)
    dest = Path(dest)
    name = f'lhb-export-{dest.name}-{abs(hash(str(dest))) % 10**8}'
    script = 'bash /solution/solve.sh' if with_solution else 'true'
    subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
    sh(['docker', 'run', '--name', name, '--network', 'none',
        '-v', f'{task / "solution"}:/solution:ro', env_tag, 'bash', '-c', script])
    try:
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        sh(['docker', 'cp', f'{name}:/app', str(dest)])
    finally:
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
    for junk in dest.rglob('__pycache__'):
        shutil.rmtree(junk, ignore_errors=True)
    return dest


def grade_repo(task, repo, out_dir=None, skip_regression=None):
    """Grade a repo directory with the task's verifier image (offline).

    Returns the reward dict; also leaves grade.json etc. in out_dir.
    """
    _, ver_tag = image_tags(task)
    tmp = None
    if out_dir is None:
        tmp = tempfile.mkdtemp(prefix='lhb-grade-')
        out_dir = tmp
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # LHB_SKIP_REGRESSION=1 (opt-in, for graders that support it) skips the
    # slow original-test-suite group when grading many near-miss variants.
    if skip_regression is None:
        skip_regression = bool(os.environ.get('LHB_SKIP_REGRESSION'))
    extra = ['-e', 'LHB_SKIP_REGRESSION=1'] if skip_regression else []
    proc = subprocess.run(
        ['docker', 'run', '--rm', '--network', 'none', *extra,
         '-v', f'{Path(repo).resolve()}:/app:ro',
         '-v', f'{out_dir.resolve()}:/logs/verifier',
         ver_tag, 'bash', '/tests/test.sh'],
        capture_output=True, text=True, timeout=3600)
    reward_file = out_dir / 'reward.json'
    if not reward_file.exists():
        raise RuntimeError(f'grader wrote no reward.json:\n{proc.stdout}\n{proc.stderr}')
    reward = json.loads(reward_file.read_text())
    grade_file = out_dir / 'grade.json'
    details = json.loads(grade_file.read_text()) if grade_file.exists() else {}
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    return reward, details


def load_validity_config(task):
    path = Path(task) / 'validity.toml'
    with open(path, 'rb') as f:
        return tomllib.load(f)


def milestone_names(reward):
    return [k for k in reward if k.startswith('m') and k[1:2].isdigit()]


def resolve_solution(entry, pristine, package, work):
    """Turn one user-supplied solution into a repo directory to grade.

    Accepts:
      - a Harbor trial dir (uses <trial>/artifacts/app, the agent's final /app)
      - a full repo dir (has pyproject.toml / setup.py / setup.cfg)
      - a dir holding just the package (e.g. sqlparse/), overlaid on pristine
      - a .diff / .patch file, applied to a copy of pristine
    Returns (repo_dir, kind).
    """
    entry = Path(entry)
    work = Path(work)
    if entry.is_dir() and (entry / 'artifacts' / 'app').is_dir():
        return entry / 'artifacts' / 'app', 'harbor-trial'
    if entry.is_dir() and any((entry / f).exists() for f in
                              ('pyproject.toml', 'setup.py', 'setup.cfg')):
        return entry, 'repo'
    if entry.is_dir() and (entry / package).is_dir():
        dest = work / entry.name
        shutil.copytree(pristine, dest)
        shutil.rmtree(dest / package)
        shutil.copytree(entry / package, dest / package)
        return dest, 'package-overlay'
    if entry.is_file() and entry.suffix in ('.diff', '.patch'):
        dest = work / entry.stem
        shutil.copytree(pristine, dest)
        for strip in range(0, 5):
            dry = subprocess.run(['patch', f'-p{strip}', '--dry-run', '-s', '-f',
                                  '-i', str(entry.resolve())], cwd=dest,
                                 capture_output=True, text=True)
            if dry.returncode == 0:
                sh(['patch', f'-p{strip}', '-s', '-f', '-i', str(entry.resolve())],
                   cwd=dest)
                return dest, f'patch(-p{strip})'
        raise ValueError(f'{entry}: patch does not apply to the pristine repo')
    raise ValueError(f'{entry}: not a trial dir, repo, package dir, or patch')
