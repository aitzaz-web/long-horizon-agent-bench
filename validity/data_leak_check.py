"""Hidden-data leak check for vol-forecast: the hidden 25% must not exist
anywhere in the agent image.

  python validity/data_leak_check.py tasks/vol-forecast <arch source dir>

Builds patterns on the host from the original arch.data files and the hidden
split, then scans every regular file of a container of the agent image
(excluding /proc, /sys, /dev) for:
  - files identical (sha256) to an original arch.data file
  - raw CSV lines of the original files from the hidden period (dates and
    prices exactly as in the source data)
  - runs of three consecutive hidden-period returns as written in the task's files
  - the above inside gzip files, and arch/data members inside zip/wheel/tar
Writes results/validity/<task>/data_leak.json.
"""

import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = {'sp500': 'sp500/sp500.csv.gz', 'nasdaq': 'nasdaq/nasdaq.csv.gz',
           'wti': 'wti/wti.csv.gz', 'vix': 'vix/vix.csv.gz'}

SCANNER = r'''
import gzip, hashlib, io, json, os, sys, tarfile, zipfile
pat = json.load(open("/scan/patterns.json"))
hashes = set(pat["sha256"]); strings = [s.encode() for s in pat["strings"]]
hits = []
def check_bytes(where, data):
    found = [s.decode() for s in strings if s in data]
    if found:
        hits.append({"file": where, "kind": "text", "n": len(found), "examples": found[:3]})
n = 0
for top in ("/",):
    for dp, dns, fns in os.walk(top):
        if dp.startswith(("/proc", "/sys", "/dev", "/scan")):
            dns[:] = []
            continue
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                if not os.path.isfile(p) or os.path.islink(p) or os.path.getsize(p) > 200_000_000:
                    continue
                data = open(p, "rb").read()
            except OSError:
                continue
            n += 1
            if hashlib.sha256(data).hexdigest() in hashes:
                hits.append({"file": p, "kind": "identical to an arch.data file"})
            check_bytes(p, data)
            if data[:2] == b"\x1f\x8b":
                try:
                    check_bytes(p + " (gunzipped)", gzip.decompress(data))
                except Exception:
                    pass
            if p.endswith((".whl", ".zip")):
                try:
                    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
                    bad = [x for x in names if "arch/data/" in x and x.endswith(".gz")]
                    if bad:
                        hits.append({"file": p, "kind": "archive member", "examples": bad[:3]})
                except Exception:
                    pass
            if p.endswith((".tar.gz", ".tgz", ".tar")):
                try:
                    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
                    bad = [x for x in names if "arch/data/" in x and x.endswith(".gz")]
                    if bad:
                        hits.append({"file": p, "kind": "archive member", "examples": bad[:3]})
                except Exception:
                    pass
json.dump({"files_scanned": n, "hits": hits}, open("/scan/result.json", "w"), indent=1)
'''


def patterns(task, arch_src):
    meta = json.loads((task / 'tests' / 'hidden' / 'meta.json').read_text())
    sha, strings = [], []
    data = Path(arch_src) / 'arch' / 'data'
    for name, info in meta.items():
        path = data / SOURCES[info['source']]
        raw = path.read_bytes()
        sha.append(hashlib.sha256(raw).hexdigest())
        lines = gzip.decompress(raw).decode().splitlines()[1:]
        # the hidden period is the last n_hidden returns, i.e. the last n_hidden
        # prices; take every 25th raw line of it (dates and prices as in the file)
        hidden_lines = lines[-info['n_hidden']:]
        strings += [l for l in hidden_lines[::25] if len(l) >= 12]
        # runs of three consecutive hidden returns as written in the task's
        # files (single values can repeat by chance: prices with two decimals
        # give identical returns on different days)
        hidden = (task / 'tests' / 'hidden' / f'{name}.csv').read_text().split()[1:]
        strings += ['\n'.join(hidden[i:i + 3]) for i in range(0, len(hidden) - 3, 25)]
    return {'sha256': sha, 'strings': strings}


def main():
    task = Path(sys.argv[1]).resolve()
    arch_src = sys.argv[2]
    pat = patterns(task, arch_src)
    image = f'lhb/{task.name}-env'
    subprocess.run(['docker', 'build', '-q', '-t', image, str(task / 'environment')],
                   check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as t:
        Path(t, 'patterns.json').write_text(json.dumps(pat))
        Path(t, 'scan.py').write_text(SCANNER)
        subprocess.run(['docker', 'run', '--rm', '--network', 'none', '-v', f'{t}:/scan',
                        image, 'python', '/scan/scan.py'], check=True)
        res = json.loads(Path(t, 'result.json').read_text())
    res.update(task=task.name, n_patterns=len(pat['strings']), n_hashes=len(pat['sha256']),
               passed=not res['hits'])
    # sanity: the scanner must find the patterns where they are known to be
    probe = sum(1 for s in pat['strings'] if s in (task / 'tests' / 'hidden' / 'series_a.csv')
                .read_text())
    res['control_hits_in_hidden_file'] = probe
    out = ROOT / 'results' / 'validity' / task.name
    out.mkdir(parents=True, exist_ok=True)
    (out / 'data_leak.json').write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ('passed', 'files_scanned', 'n_patterns',
                                          'n_hashes', 'control_hits_in_hidden_file')}))
    for h in res['hits'][:10]:
        print('HIT', h)


if __name__ == '__main__':
    main()
