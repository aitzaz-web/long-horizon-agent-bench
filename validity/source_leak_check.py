"""Check that no copy of a set of original files exists anywhere in an agent image.

  python validity/source_leak_check.py tasks/<task> ORIGINAL_DIR [OUT.json] [PUBLIC_DIR]

Used for sqlparse-tests: ORIGINAL_DIR is the maintainers' tests/ directory
(host side). Patterns: the sha256 of every file, and distinctive lines (at least
30 characters after stripping, every 3rd such line) of every text file. Every
regular file in a container of the task's agent image (except /proc, /sys,
/dev) is scanned, plus the contents of gzip files and members of zip/wheel/tar
archives. A control scan of ORIGINAL_DIR itself must find the patterns. With PUBLIC_DIR
(the part of the repository the agent is given), lines that also occur there
(for example documentation snippets the tests copied) are not patterns.
"""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCANNER = r'''
import gzip, hashlib, io, json, os, tarfile, zipfile
pat = json.load(open("/scan/patterns.json"))
hashes = set(pat["sha256"]); strings = [s.encode() for s in pat["strings"]]
hits, n = [], 0
def check(where, data):
    if hashlib.sha256(data).hexdigest() in hashes:
        hits.append({"file": where, "kind": "identical file"})
    found = [s.decode() for s in strings if s in data]
    if found:
        hits.append({"file": where, "kind": "text", "n": len(found), "examples": found[:3]})
for dp, dns, fns in os.walk("/"):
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
        check(p, data)
        if data[:2] == b"\x1f\x8b":
            try:
                check(p + " (gunzipped)", gzip.decompress(data))
            except Exception:
                pass
        try:
            if p.endswith((".whl", ".zip")):
                z = zipfile.ZipFile(io.BytesIO(data))
                for m in z.namelist():
                    check(p + "!" + m, z.read(m))
            elif p.endswith((".tar.gz", ".tgz", ".tar")):
                t = tarfile.open(fileobj=io.BytesIO(data))
                for m in t.getmembers():
                    if m.isfile():
                        check(p + "!" + m.name, t.extractfile(m).read())
        except Exception:
            pass
json.dump({"files_scanned": n, "hits": hits}, open("/scan/result.json", "w"), indent=1)
'''


def public_text(public):
    out = []
    for p in Path(public).rglob('*'):
        if p.is_file():
            try:
                out.append(p.read_text())
            except (UnicodeDecodeError, OSError):
                pass
    return '\n'.join(out)


def patterns(orig, public=None):
    sha, strings = [], []
    for p in sorted(Path(orig).rglob('*')):
        if not p.is_file() or '__pycache__' in p.parts:
            continue
        raw = p.read_bytes()
        if len(raw) >= 64:   # tiny files (e.g. an empty __init__.py) match unrelated files
            sha.append(hashlib.sha256(raw).hexdigest())
        try:
            lines = [l.strip() for l in raw.decode().splitlines() if len(l.strip()) >= 30]
        except UnicodeDecodeError:
            continue
        strings += lines[::3]
    strings = set(strings)
    dropped = 0
    if public:
        pub = public_text(public)
        kept = {x for x in strings if x not in pub}
        dropped = len(strings) - len(kept)
        strings = kept
    return {'sha256': sorted(set(sha)), 'strings': sorted(strings), 'dropped_public': dropped}


def main():
    task = Path(sys.argv[1]).resolve()
    orig = Path(sys.argv[2]).resolve()
    out = Path(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != '-' else \
        ROOT / 'results' / 'validity' / task.name / 'source_leak.json'
    pat = patterns(orig, sys.argv[4] if len(sys.argv) > 4 else None)
    image = f'lhb/{task.name}-env'
    subprocess.run(['docker', 'build', '-q', '-t', image, str(task / 'environment')],
                   check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as t:
        Path(t, 'patterns.json').write_text(json.dumps(pat))
        Path(t, 'scan.py').write_text(SCANNER)
        subprocess.run(['docker', 'run', '--rm', '--network', 'none', '-v', f'{t}:/scan',
                        image, 'python', '/scan/scan.py'], check=True)
        res = json.loads(Path(t, 'result.json').read_text())
    # control: the scanner's patterns must match the original files themselves
    control = sum(1 for p in orig.rglob('*') if p.is_file() for s in pat['strings'][:200]
                  if s in p.read_text(errors='replace'))
    res.update(task=task.name, n_patterns=len(pat['strings']), n_hashes=len(pat['sha256']),
               passed=not res['hits'], control_hits_in_original=control,
               patterns_dropped_as_public=pat['dropped_public'])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ('passed', 'files_scanned', 'n_patterns', 'n_hashes',
                                          'control_hits_in_original')}))
    for h in res['hits'][:10]:
        print('HIT', h)


if __name__ == '__main__':
    main()
