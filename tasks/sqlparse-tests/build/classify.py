"""Classify candidate mutants (run in a Python 3.12 container with pytest).

  python classify.py PRISTINE_REPO MUTANTS.json CORPUS.json FP_ORIG.json OUT.json [JOBS]

For each mutant, with the mutated file swapped into a fresh copy of the package:
  stillborn   `import sqlparse` or trivial parse/format/split fails or hangs
  differential  the behavioural fingerprint (fingerprint.py on the corpus)
              differs from the original's, or the fingerprint run times out
  maintainers   the maintainers' suite fails (or times out) on it
Mutants that are neither stillborn, nor differential, nor killed by the
maintainers are candidates for hand review (possible equivalents).
"""

import concurrent.futures as cf
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOKE = ("import sqlparse; sqlparse.parse('select a, b from t where c = 1'); "
         "sqlparse.format('select 1; select 2', reindent=True, keyword_case='upper'); "
         "sqlparse.split('select 1; select 2')")


def run(cmd, cwd, env_path, timeout):
    try:
        p = subprocess.run(cmd, cwd=cwd, env={'PYTHONPATH': env_path, 'PATH': '/usr/local/bin:/usr/bin:/bin',
                                              'PYTHONDONTWRITEBYTECODE': '1', 'HOME': '/tmp'},
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout[-2000:] + p.stderr[-2000:]
    except subprocess.TimeoutExpired:
        return 'timeout', ''


def classify(args):
    m, repo, corpus, fp_orig = args
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        lib = t / 'lib'
        shutil.copytree(Path(repo) / 'sqlparse', lib / 'sqlparse')
        (lib / 'sqlparse' / m['file']).write_text(m['src'])
        res = {'id': m['id']}
        rc, out = run([sys.executable, '-c', SMOKE], t, str(lib), 30)
        res['stillborn'] = rc != 0
        if res['stillborn']:
            res['stillborn_reason'] = str(rc) + ' ' + out[-300:]
            return res
        rc, _ = run([sys.executable, str(HERE / 'fingerprint.py'), corpus, str(t / 'fp.json')],
                    t, str(lib), 300)
        res['differential'] = rc != 0 or (t / 'fp.json').read_bytes() != Path(fp_orig).read_bytes()
        res['differential_timeout'] = rc == 'timeout'
        shutil.copytree(Path(repo) / 'tests', t / 'tests')
        rc, out = run([sys.executable, '-m', 'pytest', '-x', '-q', '-p', 'no:cacheprovider', 'tests'],
                      t, str(lib), 120)
        res['maintainers_killed'] = rc != 0
        return res


def main():
    repo, mutants, corpus, fp_orig, out = sys.argv[1:6]
    jobs = int(sys.argv[6]) if len(sys.argv) > 6 else 4
    ms = json.loads(Path(mutants).read_text())
    results = []
    with cf.ProcessPoolExecutor(jobs) as ex:
        for i, r in enumerate(ex.map(classify, [(m, repo, corpus, fp_orig) for m in ms]), 1):
            results.append(r)
            if i % 25 == 0:
                print(i, 'done', flush=True)
    Path(out).write_text(json.dumps(results, indent=1))
    sb = sum(r['stillborn'] for r in results)
    live = [r for r in results if not r['stillborn']]
    print(f"{len(results)} mutants: stillborn {sb}, differential {sum(r['differential'] for r in live)}, "
          f"maintainers kill {sum(r['maintainers_killed'] for r in live)}, "
          f"review {sum(not r['differential'] and not r['maintainers_killed'] for r in live)}")


if __name__ == '__main__':
    main()
