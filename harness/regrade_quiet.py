"""Regrade speed-scored runs one at a time on a quiet machine.

  python harness/regrade_quiet.py JOB [JOB ...]

For each job (results/jobs/<job>), grades the agent's saved /app
(<trial>/artifacts/app) with the task's verifier image and writes
results/regrades/<job>/{reward.json, grade.json, in_run_reward.json, WHY.md}.

The repository's own test suite (the "regression" gate) is skipped in the
regrade (LHB_SKIP_REGRESSION=1): it is deterministic and the code is the same
files the in-run grading tested, so its in-run result is carried over. The
official gate is: in-run regression gate passed AND every regrade gate passed.
Nothing else should run while this does (it waits for Docker to be idle of
other agent/verifier containers before each grade).
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'validity'))
from common import build_images, grade_repo  # noqa: E402


def busy_containers():
    out = subprocess.run(['docker', 'ps', '--format', '{{.Names}}'], capture_output=True,
                         text=True).stdout.split()
    return [n for n in out if 'sidecar' not in n]


def main():
    for job in sys.argv[1:]:
        jd = ROOT / 'results' / 'jobs' / job
        trial = next(t for t in jd.iterdir() if (t / 'result.json').exists())
        task = ROOT / 'tasks' / job.split('__')[0]
        in_run = json.loads((trial / 'verifier' / 'reward.json').read_text())
        in_grade = json.loads((trial / 'verifier' / 'grade.json').read_text())
        suite_gate = 'suite' if 'suite' in in_grade.get('gates', {}) else 'regression'
        reg_in_run = (in_grade.get('gates', {}).get(suite_gate) or {}).get('passed')
        while busy_containers():
            print('waiting for idle docker:', busy_containers(), flush=True)
            time.sleep(60)
        build_images(task)
        out = ROOT / 'results' / 'regrades' / job
        out.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        reward, details = grade_repo(task, trial / 'artifacts' / 'app', out, skip_regression=True)
        gates = details.get('gates', {})
        failed = [n for n, g in gates.items() if not g.get('passed')]
        reg = gates.get(suite_gate) or {}
        carried = bool(reg.get('skipped'))   # graders that honour LHB_SKIP_REGRESSION
        gate = not failed and (not carried or reg_in_run is not False)
        official = dict(reward)
        official.update(gate=float(gate), overall=float(gate),
                        score=reward.get('raw_score', reward.get('score')) if gate else 0.0,
                        in_run_score=in_run.get('score'), in_run_gate=in_run.get('gate'),
                        regression_carried_from_in_run=carried, regression_in_run=reg_in_run,
                        regrade_seconds=round(time.time() - t0))
        official['reward'] = official['score']
        (out / 'in_run_reward.json').write_text(json.dumps(in_run, indent=2))
        (out / 'reward.json').write_text(json.dumps(official, indent=2))
        (out / 'WHY.md').write_text(
            'Quiet-machine regrade (official score). The in-run grade was measured while up to '
            'ten agents and gradings shared the machine. This regrade used the same verifier '
            'on the saved /app with no other containers running. '
            + (f'The repository test-suite gate was skipped and is carried over from the '
               f'in-run grade (passed: {reg_in_run}); all other gates were rerun.' if carried
               else 'Every gate, including the test suite, was rerun.') +
            f' In-run score {in_run.get("score")}, regrade score '
            f'{official["score"]}.\n')
        print(job, 'gate', gate, 'score', official['score'], 'in-run', in_run.get('score'),
              'failed', failed, flush=True)


if __name__ == '__main__':
    main()
