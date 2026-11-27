"""Alternate-solution check: grade independent solutions with the hidden tests.

A valid grader should accept every correct solution, however it is designed.
Point this at a directory whose entries are solutions (one per entry):
  - Harbor trial dirs, full repos, package-only dirs, or .diff/.patch files
    (see common.resolve_solution). A Harbor job dir works too: its trial
    subdirectories are the entries.

Usage: python validity/alt_solutions.py tasks/<task> <solutions_dir> [--out DIR]
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (ROOT, build_images, export_repo, grade_repo,  # noqa: E402
                    load_validity_config, milestone_names, resolve_solution)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('task')
    ap.add_argument('solutions')
    ap.add_argument('--out')
    args = ap.parse_args()
    task = Path(args.task).resolve()
    sols = Path(args.solutions).resolve()
    out = Path(args.out or ROOT / 'results' / 'validity' / task.name / 'alt_solutions')
    out.mkdir(parents=True, exist_ok=True)
    package = load_validity_config(task)['package']

    build_images(task)
    entries = sorted(p for p in sols.iterdir()
                     if not p.name.startswith(('.', '_')) and
                     p.resolve() != out.resolve() and
                     (p.is_dir() or p.suffix in ('.diff', '.patch')))
    if not entries:
        sys.exit(f'no solutions found in {sols}')

    results = []
    with tempfile.TemporaryDirectory() as tmp:
        pristine = export_repo(task, Path(tmp) / '_pristine', with_solution=False)
        for entry in entries:
            row = {'name': entry.name}
            try:
                repo, kind = resolve_solution(entry, pristine, package, Path(tmp))
                reward, details = grade_repo(task, repo, out / 'grades' / entry.name)
                row.update(kind=kind, reward=reward,
                           overall=reward.get('overall') == 1,
                           failed_groups=[m for m in milestone_names(reward)
                                          if reward[m] != 1],
                           failed_tests={k: v['failed'] for k, v in
                                         details.get('groups', {}).items()
                                         if v['failed']},
                           tamper=details.get('tamper', []))
            except Exception as e:  # report and continue
                row.update(kind='error', error=str(e), overall=False)
            results.append(row)
            status = 'PASS' if row['overall'] else 'FAIL'
            print(f"{status}  {row['name']:30s} [{row.get('kind')}] "
                  f"{row.get('error') or ','.join(row.get('failed_groups', [])) or 'all groups pass'}",
                  flush=True)

    n_pass = sum(r['overall'] for r in results)
    summary = {'task': task.name, 'n_solutions': len(results),
               'n_accepted': n_pass,
               'acceptance_rate': round(n_pass / len(results), 3),
               'solutions': results}
    (out / 'alt_solutions.json').write_text(json.dumps(summary, indent=2))
    print(f'\naccepted {n_pass}/{len(results)}; wrote {out / "alt_solutions.json"}')
    print('Any FAIL from a solution you believe is correct is a candidate test '
          'bug: inspect failed_tests in the JSON before changing anything.')


if __name__ == '__main__':
    main()
