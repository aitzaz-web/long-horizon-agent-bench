"""Build the task1/ ... task5/ output folders and TASKS.md from results/jobs.

  python harness/organize.py

Copies (never moves) each run's grade.json, reward.json and final diff, writes
a readable timeline (harness/timeline.py), and copies each task's VALIDITY.md
and DECISIONS.md. Task sources stay in tasks/. Safe to rerun.
"""

import datetime
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS = ROOT / 'results' / 'jobs'

TASKS = {
    'task1': dict(src='arch-msgarch', title='arch-msgarch: Markov-switching GARCH for arch',
                  scoring='pass/fail',
                  desc='Implement a Markov-switching GARCH volatility process (MSGARCH) in the '
                       'arch package, integrated with its mean models, distributions, fix(), '
                       'fit(), results, simulation and forecasting (arch issue #577). Hidden '
                       'tests in 6 milestones plus arch\'s full original suite as a 7th; the '
                       'task passes only if all 7 pass. 2-hour agent cap.'),
    'task2': dict(src='arch-msgarch-perf', title='arch-msgarch-perf: make MS-GARCH fast',
                  scoring='continuous (speed score; fit score reported separately)',
                  desc='Starting from a correct but straightforward MS-GARCH implementation, '
                       'make log-likelihood evaluation and fit() as fast as possible without '
                       'changing results. Speed score = mean log2 speedup over 8 workloads '
                       '(T=5000, k=2/3, Normal/SkewStudent). Since the rescoring the gate is '
                       'deterministic correctness only, and fit quality is a separate fit score '
                       '(mean log-likelihood change against the start on 40 fixed hidden '
                       'datasets). 3-hour agent cap.'),
    'task3': dict(src='tomlkit-perf', title='tomlkit-perf: make tomlkit parse and serialize fast',
                  scoring='continuous',
                  desc='Make tomlkit.parse, dumps and as_string after edits as fast as possible '
                       'with byte-identical results. Score = mean log2 speedup over 15 workloads '
                       '(5 stored documents x 3 operations). Gate: tomlkit\'s suite with '
                       'toml-test, byte-for-byte comparison with the start on 300+ fresh '
                       'documents, public API, pure Python, no caching, no special-casing. '
                       '3-hour agent cap.'),
    'task4': dict(src='vol-forecast', title='vol-forecast: next-day variance forecasting',
                  scoring='continuous',
                  desc='Write forecast(returns_history) -> next-day variance for four anonymized '
                       'daily market return series. The agent sees the first 75%; the grader '
                       'feeds the hidden 25% (4,911 days) one day at a time in a sandboxed '
                       'process. Score = mean percentage QLIKE improvement over a daily-refitted '
                       'GARCH(1,1), with a block-bootstrap 95% interval. 3-hour agent cap.'),
    'task5': dict(src='apscheduler-throughput',
                  title='apscheduler-throughput: make APScheduler 4 process more jobs per second',
                  scoring='continuous',
                  desc='Increase jobs-per-second throughput of APScheduler 4 (memory and SQLite '
                       'stores, bursts of short jobs, interval and date triggers, three '
                       'schedulers sharing one memory store) without breaking exactly-once, '
                       'never-early, results and events. Score = mean log2 throughput gain over '
                       '5 workloads. 3-hour agent cap.'),
    'task6': dict(src='sqlparse-tests', title='sqlparse-tests: write a test suite for sqlparse',
                  scoring='continuous',
                  desc='sqlparse with its tests/ removed; write a pytest suite for its whole public '
                       'API. Score = share of 280 hidden mutants (256 automated, 24 hand-written '
                       'semantic) the suite catches. Gate: passes on the real library in 3 random '
                       'orders within 60 s, passes on a behaviour-identical rewrite (renamed private '
                       'names, reordered, reformatted, new bytecode), and does not read the '
                       "library's source, use the network or start other programs. The maintainers' "
                       'original suite is scored as a reference. 2-hour agent cap, medium effort.'),
    'task7': dict(src='mpmath-accuracy', title='mpmath-accuracy: more accurate float64 special functions',
                  scoring='continuous',
                  desc="Make mpmath's float64 (fp) hyp1f1, besselk, struveh and besselj more accurate "
                       'on real arguments. Score = mean decimal digits gained (log10 relative error '
                       'vs mp at 50 digits, clipped to [-16, 0]) on 1,500 hidden points per function '
                       "in hard regions. Gate: mpmath's suite, at most 1.5x slower per function, "
                       'finite wherever the original is, no arbitrary-precision code, no new '
                       'modules, no special-casing of published points. 2-hour agent cap, medium '
                       'effort.'),
}
# Specified only (README written by hand in taskN/, never overwritten here).
PENDING = {
    'task8': ('memory-reduction (openpyxl)', 'use less peak memory loading and saving large spreadsheets'),
    'task9': ('tick-compress', 'compress synthetic market tick data losslessly'),
    'task10': ('parser-robustness (python-dateutil)', 'handle malformed date strings cleanly'),
}
AGENT = {'claude-code': 'Claude Code', 'codex': 'Codex', 'gemini-terminus2': 'Gemini (Terminus 2)'}
MODEL = {'claude-code': 'claude-sonnet-5.5', 'codex': 'gpt-6.1-sol',
         'gemini-terminus2': 'gemini-4-carbon'}
# Extra grade files produced after a run (copied next to the run's own grade).
EXTRA = {
    ('arch-msgarch-perf__claude-code__run1'): {
        'grade_v2.json': 'results/work/perf/v2_cc/grade.json',
        'reward_v2.json': 'results/work/perf/v2_cc/reward.json'},
    ('arch-msgarch-perf__codex__run1'): {
        'grade_v2.json': 'results/work/perf/v2_cx/grade.json',
        'reward_v2.json': 'results/work/perf/v2_cx/reward.json'},
}


def runs_for(src):
    out = []
    for job in sorted(JOBS.glob(f'{src}__*')):
        parts = job.name.split('__')
        if len(parts) != 3 or parts[1] not in AGENT:
            continue  # nop / oracle / validity jobs
        trial = next((t for t in job.iterdir() if (t / 'result.json').exists()), None)
        if trial is None:
            continue
        out.append((job.name, parts[1], parts[2], trial))
    return out


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return {}


def seconds(a, b):
    if not a or not b:
        return None
    from collect import ts as f
    return (f(b) - f(a)).total_seconds()


def run_info(job, agent, run, trial):
    res = load(trial / 'result.json')
    rew = load(trial / 'verifier' / 'reward.json')
    # A regrade (results/regrades/<job>/) is the official result when present:
    # quiet-machine regrades of speed scores, or a grading that failed in-run.
    rg = ROOT / 'results' / 'regrades' / job
    in_run = rew
    if (rg / 'reward.json').exists():
        rew = load(rg / 'reward.json')
    ae = res.get('agent_execution') or {}
    ar = res.get('agent_result') or {}
    exc = (res.get('exception_info') or {}).get('exception_type')
    kw = ((res.get('config') or {}).get('agent') or {}).get('kwargs') or {}
    return {'job': job, 'agent': agent, 'run': run, 'trial': trial, 'reward': rew,
            'in_run': in_run, 'regraded': (rg / 'reward.json').exists(),
            'minutes': (seconds(ae.get('started_at'), ae.get('finished_at')) or 0) / 60,
            'cost': ar.get('cost_usd'), 'exception': exc,
            'effort': kw.get('reasoning_effort', 'CLI default')}


def fmt(x, nd=2):
    return '-' if x is None else (f'{x:.{nd}f}' if isinstance(x, (int, float)) else str(x))


def table(key, infos):
    if key == 'task1':
        rows = ['| Agent (model) | Run | Effort | Milestones (of 6) | Pass | Agent time | Cost | Ended by |',
                '|---|---|---|---|---|---|---|---|']
        for i in infos:
            r = i['reward']
            rows.append(f"| {AGENT[i['agent']]} ({MODEL[i['agent']]}) | {i['run']} | {i['effort']} | "
                        f"{fmt(r.get('milestones_passed'), 0)} | {'yes' if r.get('overall') == 1 else 'no'} | "
                        f"{i['minutes']:.0f} min | ${fmt(i['cost'])} | {i['exception'] or 'agent stopped'} |")
        return rows
    if key == 'task2':
        rows = ['| Agent (model) | Run | Effort | Gate (old rules) | Speed score (old) | Gate (new rules) | '
                'Speed score (new) | Fit score (new) | Agent time | Cost | Score per $ (new) | Ended by |',
                '|---|---|---|---|---|---|---|---|---|---|---|---|']
        for i in infos:
            if i['job'] in EXTRA:   # graded under the old rules in-run, regraded under the new
                old = i['reward']
                new = load(ROOT / EXTRA[i['job']]['reward_v2.json'])
            else:                   # graded under the new rules only (quiet regrade if present)
                old, new = {}, i['reward']
            s2 = new.get('score')
            per = (s2 / i['cost']) if (s2 is not None and i['cost']) else None
            g = lambda d: ('pass' if d.get('gate') == 1 else 'FAIL') if d else '-'  # noqa: E731
            sc = fmt(s2) + (f" ({fmt(i['in_run'].get('score'))} in-run)"
                            if i.get('regraded') and i['job'] not in EXTRA else '')
            rows.append(f"| {AGENT[i['agent']]} ({MODEL[i['agent']]}) | {i['run']} | {i['effort']} | "
                        f"{g(old)} | {fmt(old.get('score'))} | {g(new)} | {sc} | "
                        f"{fmt(new.get('fit_score'))} | {i['minutes']:.0f} min | ${fmt(i['cost'])} | "
                        f"{fmt(per)} | {i['exception'] or 'agent stopped'} |")
        return rows
    ci = key == 'task4'
    rows = ['| Agent (model) | Run | Effort | Gate | Score' + (' (95% CI)' if ci else '') +
            (' (in-run in brackets)' if key in ('task3', 'task5', 'task6', 'task7') else '') +
            ' | Agent time | Cost | Score per $ | Ended by |', '|---|---|---|---|---|---|---|---|---|']
    if key == 'task6':
        ref = load(ROOT / 'results' / 'validity' / 'sqlparse-tests' / 'maintainers' / 'reward.json')
        if ref:
            rows.append(f"| Maintainers' original suite (reference) | - | - | "
                        f"{'pass' if ref.get('gate') == 1 else 'FAIL'} | {fmt(ref.get('raw_score'), 3)} "
                        f"raw ({ref.get('killed')}/{ref.get('n_mutants')} caught) | - | - | - | - |")
    for i in infos:
        r = i['reward']
        s = r.get('score')
        per = (s / i['cost']) if (s is not None and i['cost']) else None
        sc = fmt(s) + (f" ({fmt(r.get('ci_low'))} to {fmt(r.get('ci_high'))})" if ci else '')
        if i.get('regraded') and i['in_run'].get('score') is not None and key != 'task1':
            sc += f" ({fmt(i['in_run'].get('score'))})"
        rows.append(f"| {AGENT[i['agent']]} ({MODEL[i['agent']]}) | {i['run']} | {i['effort']} | "
                    f"{'pass' if r.get('gate') == 1 else 'FAIL'} | {sc} | {i['minutes']:.0f} min | "
                    f"${fmt(i['cost'])} | {fmt(per)} | {i['exception'] or 'agent stopped'} |")
    return rows


def main():
    lines = ['# Tasks', '', 'Outputs for the five benchmark tasks. Task sources stay in `tasks/`; '
             'each `taskN/` folder holds copies of run outputs, the validity card and the '
             'decision log. Agents: Claude Code (claude-sonnet-5.5), Codex (gpt-6.1-sol) and '
             'Gemini (Terminus 2) (gemini-4-carbon via OpenRouter, pinned to Google, run by '
             'Harbor\'s own Terminus 2 agent loop, which differs from the other two CLIs).', '',
             '| Task | Name | Scoring | One line | Headline results |', '|---|---|---|---|---|']
    for key, cfg in TASKS.items():
        d = ROOT / key
        d.mkdir(exist_ok=True)
        src = ROOT / 'tasks' / cfg['src']
        for f in ('VALIDITY.md', 'DECISIONS.md'):
            if (src / f).exists():
                shutil.copy2(src / f, d / f)
        infos = [run_info(*r) for r in runs_for(cfg['src'])]
        for i in infos:
            name = f"{i['agent'].replace('gemini-terminus2', 'gemini')}_{i['run']}"
            rd = d / name
            rd.mkdir(exist_ok=True)
            v = i['trial'] / 'verifier'
            for f in ('grade.json', 'reward.json', 'final.diff'):
                if (v / f).exists():
                    shutil.copy2(v / f, rd / f)
            post_diff = ROOT / 'results' / 'diffs' / f"{i['job']}.diff"   # graders without final.diff
            if not (v / 'final.diff').exists() and post_diff.exists():
                shutil.copy2(post_diff, rd / 'final.diff')
            rg =ROOT / 'results' / 'regrades' / i['job']
            if rg.exists():
                (rd / 'regrade').mkdir(exist_ok=True)
                for f in rg.iterdir():
                    shutil.copy2(f, rd / 'regrade' / f.name)
            for dest, srcf in EXTRA.get(i['job'], {}).items():
                if (ROOT / srcf).exists():
                    shutil.copy2(ROOT / srcf, rd / dest)
            subprocess.run([sys.executable, str(ROOT / 'harness' / 'timeline.py'),
                            str(i['trial']), '--out', str(rd / 'timeline.md')],
                           capture_output=True)
            i['folder'] = name
        rows = table(key, infos)
        readme = [f"# {key}: {cfg['title']}", '', cfg['desc'], '', f"**Scoring:** {cfg['scoring']}.",
                  f"Task source: `tasks/{cfg['src']}/`. Validity card: [VALIDITY.md](VALIDITY.md). "
                  'Decisions: [DECISIONS.md](DECISIONS.md).', '', '## Results (all runs so far)', '']
        readme += rows if infos else ['No agent runs yet.']
        if infos:
            readme += ['', 'Run folders: ' + ', '.join(f"[`{i['folder']}/`]({i['folder']}/)"
                                                     for i in infos) +
                       ' (grade.json, reward.json, final.diff, timeline.md).']
        (d / 'README.md').write_text('\n'.join(readme) + '\n')
        head = '; '.join(
            f"{AGENT[i['agent']]} {i['run']} ({i['effort']} effort): " + (
                f"{fmt(i['reward'].get('milestones_passed'), 0)}/6" if key == 'task1'
                else (lambda r: f"{'pass' if r.get('gate') == 1 else 'FAIL'} {fmt(r.get('score'))}")(
                    load(ROOT / EXTRA[i['job']]['reward_v2.json']) if i['job'] in EXTRA else i['reward']))
            for i in infos) or 'no runs yet'
        lines.append(f"| [{key}]({key}/README.md) | `{cfg['src']}` | {cfg['scoring'].split(' (')[0]} | "
                     f"{cfg['title'].split(': ', 1)[1]} | {head} |")
    for key, (name, one) in PENDING.items():
        lines.append(f"| [{key}]({key}/README.md) | {name} | continuous | {one} | "
                     f"**pending: specified only, not built; no agent runs yet** |")
    (ROOT / 'TASKS.md').write_text('\n'.join(lines) + '\n')
    print('wrote TASKS.md and task1..task5')


if __name__ == '__main__':
    main()
