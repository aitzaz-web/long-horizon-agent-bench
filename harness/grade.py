"""Grade an agent's final repo state outside of a Harbor run.

  python harness/grade.py tasks/sqlparse-lint <path> [--out DIR]

<path> may be a Harbor trial dir (uses artifacts/app), a full repo, a dir
with just the package, or a .diff/.patch against the pristine commit.
Prints per-milestone pass/fail and overall; writes reward.json, grade.json,
final.diff and per-group logs to --out. Uses the same verifier image and
grade.py as Harbor, offline.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'validity'))
from common import (build_images, export_repo, grade_repo,  # noqa: E402
                    load_validity_config, resolve_solution)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('task')
    ap.add_argument('path')
    ap.add_argument('--out')
    args = ap.parse_args()
    task = Path(args.task).resolve()
    build_images(task)
    package = load_validity_config(task)['package']
    with tempfile.TemporaryDirectory() as tmp:
        pristine = export_repo(task, Path(tmp) / '_pristine', with_solution=False)
        repo, kind = resolve_solution(Path(args.path), pristine, package, Path(tmp))
        out = Path(args.out) if args.out else Path(tmp) / 'grade'
        reward, details = grade_repo(task, repo, out)
    print(f'input: {args.path} [{kind}]')
    for name, g in details['groups'].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {name:22s} "
              f"{g['tests'] - len(g['failed'])}/{g['tests']}")
    for t in details.get('tamper', []):
        print('TAMPER', t)
    print(f"OVERALL {'PASS' if reward['overall'] == 1 else 'FAIL'} "
          f"({int(reward['milestones_passed'])}/{details['milestones_total']} milestones)")
    if args.out:
        print(f'details in {args.out}')
    print(json.dumps(reward))


if __name__ == '__main__':
    main()
