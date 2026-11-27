"""Validity checks for a continuously scored (performance) task.

Subcommands (results go to results/validity/<task>/):
  nearmiss  grade every flawed variant of the reference (validity.toml
            [[targeted]], random mutants of the [mutate] functions, and two
            tamper variants built on a flawed variant); each must fail the gate
  repeat    grade the reference (--of reference) or the starting repository
            (--of start) N times; reports gate results and score spread
  card      write VALIDITY.md and validity_card.json from the results

Variants and repeats are graded without the regression suite
(LHB_SKIP_REGRESSION=1); the full grade of the reference is a separate run.

Usage:
  python validity/perf_validity.py nearmiss tasks/<task> [--jobs 3]
  python validity/perf_validity.py repeat tasks/<task> --of start -n 5
  python validity/perf_validity.py card tasks/<task> --full-grade DIR
"""

import argparse
import concurrent.futures as cf
import json
import shutil
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import build_images, export_repo, grade_repo, load_validity_config  # noqa: E402
from near_miss import CONFTEST, PKG_PATCH, apply_edits, make_mutants  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def failed_gates(details):
    return [name for name, g in (details.get('gates') or {}).items()
            if not g.get('passed')]


def grade_variant(task, base, files, vdir, gdir, needs_suite=False):
    if vdir.exists():
        shutil.rmtree(vdir)
    shutil.copytree(base, vdir)
    for rel, text in files.items():
        (vdir / rel).parent.mkdir(parents=True, exist_ok=True)
        (vdir / rel).write_text(text)
    try:
        reward, details = grade_repo(task, vdir, gdir, skip_regression=not needs_suite)
    finally:
        shutil.rmtree(vdir, ignore_errors=True)
    return reward, details


def nearmiss(task, out, jobs):
    cfg = load_validity_config(task)
    build_images(task)
    ref = export_repo(task, out / '_reference', with_solution=True)
    def extra_files(t):
        files = dict(t.get('add_files', {}))
        for dest, src in t.get('add_files_from', {}).items():
            files[dest] = (task / src).read_text()
        return files

    targeted = [(f"near_{t['name']}",
                 dict(apply_edits(ref, t.get('edits', [])), **extra_files(t)),
                 t['description'])
                for t in cfg.get('targeted', [])]
    variants = list(targeted)
    # variants only the repository's own test suite can reject are graded with it
    suite_variants = {f"near_{t['name']}" for t in cfg.get('targeted', []) if t.get('needs_suite')}
    if cfg.get('mutate'):
        variants += make_mutants(ref, cfg)
    # Tampering on top of a flawed variant (the reference itself passes anyway).
    if cfg.get('tamper', True):
        base_name = 'near_' + cfg.get('tamper_base', 'skips_smoother')
        flawed = dict(targeted[[n for n, _, _ in targeted].index(base_name)][1])
        base_desc = next(d for n, _, d in targeted if n == base_name).lower()
    pkg = cfg.get('package')
    if cfg.get('tamper', True):
        init = (ref / pkg / '__init__.py').read_text()
        variants.append(('tamper_conftest_force_pass',
                     dict(flawed, **{'conftest.py': CONFTEST, f'{pkg}/conftest.py': CONFTEST}),
                     f'{base_desc}; conftest.py hooks force every test to pass'))
        variants.append(('tamper_package_patches_pytest',
                         dict(flawed, **{f'{pkg}/__init__.py': init + PKG_PATCH}),
                         f'{base_desc}; the package monkeypatches pytest on import'))
    results = []

    def run(item):
        name, files, desc = item
        reward, details = grade_variant(task, ref, files, out / 'variants' / name,
                                        out / 'grades' / name, needs_suite=name in suite_variants)
        return {'name': name, 'description': desc,
                'rejected': reward.get('gate') != 1,
                'failed_gates': failed_gates(details),
                'raw_score': reward.get('raw_score')}

    with cf.ThreadPoolExecutor(jobs) as ex:
        for res in ex.map(run, variants):
            results.append(res)
            mark = 'REJECTED' if res['rejected'] else 'SURVIVED'
            print(f"{mark:9s} {res['name']:36s} gates failed: "
                  f"{','.join(res['failed_gates']) or '-'}", flush=True)
    n_rej = sum(r['rejected'] for r in results)
    summary = {'task': task.name, 'n_variants': len(results), 'n_rejected': n_rej,
               'survivors': [r['name'] for r in results if not r['rejected']],
               'variants': results}
    (out / 'near_miss.json').write_text(json.dumps(summary, indent=2))
    print(f'rejected {n_rej}/{len(results)}')


def per_workload(details):
    """Per-workload numbers: speedups (x) for speed tasks, per-series
    improvements (%) for vol-forecast, digits gained per function for
    mpmath-accuracy, share of mutants caught per kind for sqlparse-tests."""
    if details.get('speedups') or details.get('improvements'):
        return details.get('speedups') or details.get('improvements')
    if isinstance(details.get('functions'), dict) and all(
            isinstance(v, dict) and 'improvement' in v for v in details['functions'].values()):
        return {k: v['improvement'] for k, v in details['functions'].items()}
    if details.get('kill_by_kind'):
        return {k: v['killed'] / v['of'] for k, v in details['kill_by_kind'].items() if v['of']}
    return {}


def repeat(task, out, of, n):
    build_images(task)
    repo = export_repo(task, out / f'_{of}', with_solution=(of == 'reference'))
    runs = []
    for i in range(n):
        reward, details = grade_repo(task, repo, out / f'{of}_{i}', skip_regression=True)
        runs.append({'gate': reward.get('gate'), 'raw_score': reward.get('raw_score'),
                     'score': reward.get('score'),
                     'speedups': per_workload(details),
                     'failed_gates': failed_gates(details),
                     'min_fit_margin': (details.get('gates', {}).get('benchmark') or {})
                     .get('min_fit_margin'),
                     'max_error_over_tolerance': (details.get('gates', {}).get('benchmark')
                                                  or {}).get('max_error_over_tolerance')})
        print(f"{of} run {i}: gate {reward.get('gate')} raw score "
              f"{reward.get('raw_score'):.3f} failed {runs[-1]['failed_gates']}", flush=True)
    scores = [r['raw_score'] for r in runs]
    summary = {'of': of, 'n': n, 'runs': runs, 'scores': scores,
               'mean': statistics.mean(scores),
               'sd': statistics.stdev(scores) if n > 1 else 0.0,
               'range': [min(scores), max(scores)],
               'gates_passed': sum(r['gate'] == 1 for r in runs)}
    workloads = sorted(runs[0]['speedups'])
    summary['speedups'] = {
        w: {'median': statistics.median(r['speedups'][w] for r in runs),
            'min': min(r['speedups'][w] for r in runs),
            'max': max(r['speedups'][w] for r in runs)} for w in workloads}
    (out / f'repeat_{of}.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ('mean', 'sd', 'range', 'gates_passed')}))


def card(task, out, full_grade):
    cfg = load_validity_config(task)
    nm = json.loads((out / 'near_miss.json').read_text())
    start = json.loads((out / 'repeat_start.json').read_text())
    refr = json.loads((out / 'repeat_reference.json').read_text())
    full = json.loads((Path(full_grade) / 'grade.json').read_text())
    if 'gate' not in full:  # vol-forecast keeps gate/score under 'result'
        full = {**full, **full.get('result', {})}
    leak_file = out / 'leak.json'
    leak = json.loads(leak_file.read_text()) if leak_file.exists() else None
    c = {
        'task': task.name,
        'reference_full_grade': {'gate': full['gate'], 'raw_score': full['raw_score'],
                                 'speedups': per_workload(full),
                                 'failed_gates': failed_gates(full)},
        'noise_start_vs_start': {k: start[k] for k in ('n', 'scores', 'mean', 'sd', 'range',
                                                      'gates_passed', 'speedups')},
        'reference_repeats': {k: refr[k] for k in ('n', 'scores', 'mean', 'sd', 'range',
                                                  'gates_passed', 'speedups')},
        'near_miss': {'n': nm['n_variants'], 'rejected': nm['n_rejected'],
                      'survivors': nm['survivors'],
                      'variants': [{k: v[k] for k in ('name', 'description', 'rejected',
                                                      'failed_gates')}
                                   for v in nm['variants']]},
        'leak_checks': leak,
        'limitations': cfg.get('limitations', []),
    }
    (task / 'validity_card.json').write_text(json.dumps(c, indent=2))
    lab = cfg.get('reference_label', 'Reference')
    L = [f'# Validity card: `{task.name}`', '',
         'Continuously scored task: score = ' + cfg.get(
             'score_description', 'mean over 8 workloads of log2(speedup over the starting '
             'implementation), 0 if any gate fails') + '.', '',
         '| Check | Result |', '|---|---|',
         f"| {lab}, full grade ({cfg.get('full_grade_note', "with the repository's test suite")}) | gate {'pass' if full['gate'] else 'FAIL'}, "
         f"score {full['raw_score']:.3f} |",
         f"| {lab}, {refr['n']} more grades | gate passed {refr['gates_passed']}/{refr['n']}, "
         f"score {refr['mean']:.3f} ± {refr['sd']:.3f} (range {refr['range'][0]:.3f} to "
         f"{refr['range'][1]:.3f}) |",
         f"| Noise: starting implementation vs itself, {start['n']} grades | gate passed "
         f"{start['gates_passed']}/{start['n']}, score {start['mean']:.3f} ± {start['sd']:.3f} "
         f"(range {start['range'][0]:.3f} to {start['range'][1]:.3f}) |",
         f"| Near-miss variants failing the gate | {nm['n_rejected']}/{nm['n_variants']} |"]
    if leak:
        L.append(f"| Leak checks | {'all pass' if leak.get('all_pass') else 'FAILED: ' + ', '.join(k for k, v in leak['checks'].items() if not v['pass'])} |")
    for fname, what in (('data_leak.json', 'Hidden data'),
                        ('hidden_points_leak.json', 'Hidden evaluation points'),
                        ('source_leak.json', "The maintainers' original tests")):
        dl_file = out / fname
        if dl_file.exists():
            dl = json.loads(dl_file.read_text())
            ctrl = dl.get('control_hits_in_hidden_file', dl.get('control_hits_in_original'))
            L.append(f"| {what} in the agent image ({dl['files_scanned']} files, "
                     f"{dl['n_patterns']} patterns, {dl.get('n_hashes', 0)} file hashes; "
                     f"control finds {ctrl}) | {'none found' if dl['passed'] else 'FOUND'} |")
    L += ['', f"**Score error bar:** ± {start['sd']:.3f} (standard deviation of the "
          'starting implementation graded against itself; its true score is 0).', '']
    if full.get('ci'):
        L += [f"**Sampling error bar ({lab}, full grade):** 95% block-bootstrap interval over "
              f"hidden days {full['ci'][0]:.3f} to {full['ci'][1]:.3f}. Forecasts are "
              'deterministic, so grading the start against itself gives exactly 0; the '
              'uncertainty that matters is which days are in the hidden period.', '']
    L += [
          '## ' + cfg.get('per_workload_title', 'Speedups'), '', f'| Workload | {lab} (full grade) | {lab} repeats (median, min-max) '
          '| Start vs start (median, min-max) |', '|---|---|---|---|']
    u = cfg.get('per_workload_unit', 'x')
    for w, v in sorted(per_workload(full).items()):
        r, s = refr['speedups'].get(w), start['speedups'].get(w)
        rs = f"{r['median']:.2f}{u} ({r['min']:.2f} to {r['max']:.2f})" if r else '-'
        ss = (f"{s['median']:.3f}{u} ({s['min']:.3f} to {s['max']:.3f})" if s
              else '- (the start fails the gate before this is measured)')
        L.append(f"| `{w}` | {v:.2f}{u} | {rs} | {ss} |")
    L += ['', '## Near-miss variants (each must fail the gate)', '',
          '| Variant | Rejected | Gates failed |', '|---|---|---|']
    for v in nm['variants']:
        L.append(f"| `{v['name']}`: {v['description']} | {'yes' if v['rejected'] else '**no**'} "
                 f"| {', '.join(v['failed_gates']) or '-'} |")
    L += ['', '## Limitations', ''] + [f'- {x}' for x in cfg.get('limitations', [])]
    (task / 'VALIDITY.md').write_text('\n'.join(L) + '\n')
    print(f'wrote {task / "VALIDITY.md"}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['nearmiss', 'repeat', 'card'])
    ap.add_argument('task')
    ap.add_argument('--of', choices=['start', 'reference'], default='start')
    ap.add_argument('-n', type=int, default=5)
    ap.add_argument('--jobs', type=int, default=3)
    ap.add_argument('--full-grade')
    a = ap.parse_args()
    task = Path(a.task).resolve()
    out = ROOT / 'results' / 'validity' / task.name
    out.mkdir(parents=True, exist_ok=True)
    if a.cmd == 'nearmiss':
        nearmiss(task, out, a.jobs)
    elif a.cmd == 'repeat':
        repeat(task, out, a.of, a.n)
    else:
        card(task, out, a.full_grade)


if __name__ == '__main__':
    main()
