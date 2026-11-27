"""Build the validity card (markdown + JSON) for a task.

Uses existing results under results/validity/<task>/ and runs any missing
piece (alignment always re-runs; it is instant):
  leak/leak.json             validity/leak_check.py
  near_miss/near_miss.json   validity/near_miss.py
  alt_solutions/alt_solutions.json   validity/alt_solutions.py (optional)

Writes tasks/<task>/VALIDITY.md and tasks/<task>/validity_card.json.

Usage: python validity/card.py tasks/<task> [--rerun] [--solutions DIR]
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alignment  # noqa: E402
from common import ROOT, load_validity_config  # noqa: E402

HERE = Path(__file__).resolve().parent


def run(script, *args):
    subprocess.run([sys.executable, str(HERE / script), *args], check=False)


def load(path):
    return json.loads(path.read_text()) if path.exists() else None


def diff_stats(pristine, reference):
    proc = subprocess.run(['diff', '-ruN', '--exclude', '__pycache__',
                           str(pristine), str(reference)],
                          capture_output=True, text=True)
    files = [l[4:].split('\t')[0] for l in proc.stdout.splitlines()
             if l.startswith('+++ ')]
    added = sum(1 for l in proc.stdout.splitlines()
                if l.startswith('+') and not l.startswith('+++'))
    removed = sum(1 for l in proc.stdout.splitlines()
                  if l.startswith('-') and not l.startswith('---'))
    files = [str(Path(f).relative_to(reference)) for f in files]
    return {'files_changed': files, 'lines_added': added,
            'lines_removed': removed}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('task')
    ap.add_argument('--rerun', action='store_true',
                    help='re-run leak checks and near-miss even if results exist')
    ap.add_argument('--solutions', help='directory of alternate solutions to grade')
    args = ap.parse_args()
    task = Path(args.task).resolve()
    res_dir = ROOT / 'results' / 'validity' / task.name
    cfg = load_validity_config(task)

    if args.rerun or not (res_dir / 'leak' / 'leak.json').exists():
        run('leak_check.py', str(task))
    if args.rerun or not (res_dir / 'near_miss' / 'near_miss.json').exists():
        run('near_miss.py', str(task))
    if args.solutions:
        run('alt_solutions.py', str(task), args.solutions)
    run('alignment.py', str(task))

    leak = load(res_dir / 'leak' / 'leak.json')
    nm = load(res_dir / 'near_miss' / 'near_miss.json')
    alt = load(res_dir / 'alt_solutions' / 'alt_solutions.json')
    align = load(res_dir / 'alignment' / 'alignment.json')
    ref_grade = load(res_dir / 'near_miss' / 'grades' / 'reference' / 'grade.json')

    import tomllib
    task_toml = tomllib.loads((task / 'task.toml').read_text())
    meta = task_toml.get('metadata', {})

    stats = None
    if (res_dir / 'near_miss' / '_reference').exists():
        stats = diff_stats(res_dir / 'near_miss' / '_pristine',
                           res_dir / 'near_miss' / '_reference')

    equivalent = {e['name']: e['reason'] for e in cfg.get('equivalent', [])}
    nm_block = None
    if nm:
        non_equiv = [v for v in nm['variants'] if v['name'] not in equivalent]
        rej = sum(v['rejected'] for v in non_equiv)
        removal = [v for v in nm['variants'] if 'target_milestone' in v]
        nm_block = {
            'variants': nm['n_variants'],
            'rejected': nm['n_rejected'],
            'rejection_rate_raw': nm['rejection_rate'],
            'reviewed_equivalent': sorted(equivalent),
            'rejection_rate_excluding_equivalent':
                round(rej / len(non_equiv), 3) if non_equiv else None,
            'unexplained_survivors': [v['name'] for v in nm['variants']
                                      if not v['rejected']
                                      and v['name'] not in equivalent],
            'milestone_removals_detected':
                f"{sum(v['target_milestone_failed'] for v in removal)}/{len(removal)}",
            'tamper_variants_rejected':
                f"{sum(v['rejected'] for v in nm['variants'] if v['name'].startswith('tamper'))}"
                f"/{sum(1 for v in nm['variants'] if v['name'].startswith('tamper'))}",
            'dependency_matrix': {v['target_milestone']: v['failed_groups']
                                  for v in removal},
        }

    tests_per_group = ({k: v['tests'] for k, v in ref_grade['groups'].items()}
                       if ref_grade else None)
    grader_seconds = (round(sum(v['seconds'] for v in ref_grade['groups'].values()), 1)
                      if ref_grade else None)

    card = {
        'task': task.name,
        'repo': meta.get('repo'), 'commit': meta.get('commit'),
        'milestones': meta.get('milestones'),
        'reference_solution': stats,
        'hidden_tests_per_group': tests_per_group,
        'grader_seconds_for_reference': grader_seconds,
        'near_miss': nm_block,
        'alternate_solutions': None if not alt else {
            'graded': alt['n_solutions'], 'accepted': alt['n_accepted'],
            'acceptance_rate': alt['acceptance_rate'],
            'rejected': [s['name'] for s in alt['solutions'] if not s['overall']]},
        'alignment': None if not align else {
            'test_functions': align['n_tests'], 'flagged': align['flagged'],
            'grader_checks': len(align.get('grader_checks', [])),
            'prompt_sentences_quoted': f"{align['spec_sentences_covered']}/{align['spec_sentences']}"},
        'leak_checks': None if not leak else {
            k: v['pass'] for k, v in leak['checks'].items()},
        'limitations': cfg.get('limitations', []),
    }
    (task / 'validity_card.json').write_text(json.dumps(card, indent=2) + '\n')
    (task / 'VALIDITY.md').write_text(render(card, nm, equivalent, align))
    print(f'wrote {task / "VALIDITY.md"} and {task / "validity_card.json"}')


def yesno(b):
    return 'PASS' if b else '**FAIL**'


def render(c, nm, equivalent, align):
    L = [f"# Validity card: `{c['task']}`", '',
         f"Generated by `validity/card.py`. Repo "
         f"{c['repo']} @ `{(c['commit'] or '')[:12]}`.", '']
    L += ['## Summary', '', '| Check | Result |', '|---|---|']
    n = c['near_miss']
    if n:
        L.append(f"| Near-miss variants rejected | {n['rejected']}/{n['variants']} raw "
                 f"({n['rejection_rate_raw']:.0%}); "
                 f"{n['rejection_rate_excluding_equivalent']:.0%} excluding "
                 f"{len(n['reviewed_equivalent'])} reviewed-equivalent mutant(s) |")
        L.append(f"| Milestone removals caught by their milestone | {n['milestone_removals_detected']} |")
        L.append(f"| Grader-tampering variants rejected | {n['tamper_variants_rejected']} |")
    a = c['alternate_solutions']
    L.append('| Independent solutions accepted | ' +
             (f"{a['accepted']}/{a['graded']}" if a else 'not measured yet') + ' |')
    al = c['alignment']
    if al:
        L.append(f"| Tests without a matching prompt sentence | {len(al['flagged'])} of "
                 f"{al['test_functions']} test functions (+{al['grader_checks']} grader checks) |")
    if c['leak_checks']:
        L.append('| Leak checks | ' + ', '.join(
            f"{k} {yesno(v)}" for k, v in c['leak_checks'].items()) + ' |')
    L.append('')

    L += ['## Task facts', '']
    r = c['reference_solution']
    if r:
        L.append(f"- Reference solution: {len(r['files_changed'])} files, "
                 f"+{r['lines_added']} / -{r['lines_removed']} lines: "
                 + ', '.join(f'`{f}`' for f in r['files_changed']))
    if c['hidden_tests_per_group']:
        L.append('- Hidden tests per group (pytest cases): ' + ', '.join(
            f"{k} {v}" for k, v in c['hidden_tests_per_group'].items()))
    if c['grader_seconds_for_reference'] is not None:
        L.append(f"- Grader runtime on the reference: {c['grader_seconds_for_reference']}s of pytest")
    L.append('')

    if nm:
        L += ['## 1. Near-miss variants', '',
              'Each variant is the reference with one flaw. **Rejected** = grader `overall` is 0.', '',
              '| Variant | Flaw | Result | Groups failing |', '|---|---|---|---|']
        for v in nm['variants']:
            res = 'rejected' if v['rejected'] else (
                'survived (equivalent)' if v['name'] in equivalent else '**SURVIVED**')
            L.append(f"| `{v['name']}` | {v['description']} | {res} | "
                     f"{', '.join(v['failed_groups']) or '-'} |")
        L.append('')
        for name, why in equivalent.items():
            L.append(f'- `{name}` reviewed as equivalent: {why}')
        L += ['', '**Milestone dependency matrix** (removing a milestone also fails these groups):', '']
        for m, failed in n['dependency_matrix'].items():
            L.append(f"- remove `{m}` → fails {', '.join(failed)}")
        L.append('')

    L += ['## 2. Alternate solutions', '']
    if a:
        L += ['| Solution | Accepted | Failing groups |', '|---|---|---|']
        alt_full = load(ROOT / 'results' / 'validity' / c['task'] / 'alt_solutions' / 'alt_solutions.json')
        for s in alt_full['solutions']:
            L.append(f"| `{s['name']}` | {'yes' if s['overall'] else '**no**'} | "
                     f"{', '.join(s.get('failed_groups', [])) or s.get('error', '-')} |")
    else:
        L.append('Not measured yet. Run `python validity/card.py tasks/'
                 f"{c['task']} --solutions DIR` with independently written solutions.")
    L.append('')

    L += ['## 3. Spec-test alignment', '']
    if al:
        L.append(f"{al['test_functions']} test functions and {al['grader_checks']} grader checks, each mapped "
                 f"to the prompt sentence(s) requiring it. Flagged: **{len(al['flagged'])}**. "
                 f"Prompt sentences quoted by at least one check: {al['prompt_sentences_quoted']} "
                 '(the rest are context or definitions).')
        L += ['', alignment.to_markdown(align), '']

    L += ['## 4. Leak checks', '']
    if c['leak_checks']:
        for k, v in c['leak_checks'].items():
            L.append(f'- {k}: {yesno(v)}')
    L += ['', '## Known limitations', '']
    L += [f'- {x}' for x in c['limitations']]
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    main()
