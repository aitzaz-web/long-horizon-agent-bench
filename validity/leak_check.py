"""Leak checks for a Harbor task.

Copies the task, replaces solution/solve.sh with a probe, and runs it with the
oracle agent. The oracle runs in the *agent phase*, so the probe sees exactly
what an agent would: same image, same files, same network policy, no tests yet.

The probe asserts:
  - no_git:         no .git directory anywhere in the filesystem
  - no_tests_dir:   /tests does not exist during the agent phase
  - no_test_files:  no file anywhere has a hidden test file's name (except
                    generic names like Dockerfile) or identical contents
                    (sha256), so renamed copies are caught too
  - no_network:     outbound TCP to several public hosts fails

Usage: python validity/leak_check.py tasks/<task> [--json out.json]
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROBE = r'''#!/bin/bash
cat > /tmp/probe.py <<'PY'
import hashlib, json, os, socket, sys
spec = json.load(open("/solution/hidden.json"))
hidden = set(spec["names"])
by_size = {}
for h in spec["files"]:
    by_size.setdefault(h["size"], set()).add(h["sha256"])
skip = ("/proc", "/sys", "/dev", "/logs", "/installed-agent", "/oracle", "/solution")
gits, found = [], []
for root, dirs, files in os.walk("/"):
    if root.startswith(skip):
        dirs[:] = []
        continue
    if ".git" in dirs:
        gits.append(os.path.join(root, ".git"))
    for f in files:
        path = os.path.join(root, f)
        if f in hidden:
            found.append(path + " (name)")
            continue
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            size = os.path.getsize(path)
            if size in by_size:
                digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
                if digest in by_size[size]:
                    found.append(path + " (contents)")
        except OSError:
            pass
# Harbor's egress sidecar transparently proxies TCP, so a bare connect()
# "succeeds" even when blocked. Only count it as open if real bytes come back.
import urllib.request
def fetch(u):
    try:
        return len(urllib.request.urlopen(u, timeout=8).read(256)) > 0
    except Exception:
        return False
URLS = ["https://pypi.org/simple/", "https://github.com/", "http://example.com/", "http://1.1.1.1/"]
net = {u: ("REACHABLE" if fetch(u) else "blocked") for u in URLS}
res = {
    "no_git": {"pass": not gits, "detail": gits[:20]},
    "no_tests_dir": {"pass": not os.path.exists("/tests"), "detail": "/tests exists" if os.path.exists("/tests") else ""},
    "no_test_files": {"pass": not found, "detail": found[:20]},
    "no_network": {"pass": all(v == "blocked" for v in net.values()), "detail": net},
}
json.dump(res, open("/tmp/leak_probe.json", "w"), indent=2)
PY
python3 /tmp/probe.py
'''

# Runs in the verifier phase (shared mode = same container) and just reports.
CHECK = r'''#!/bin/bash
mkdir -p /logs/verifier
cp /tmp/leak_probe.json /logs/verifier/leak_probe.json 2>/dev/null || echo '{}' > /logs/verifier/leak_probe.json
python3 - <<'PY'
import json
r = json.load(open("/logs/verifier/leak_probe.json"))
import urllib.request
def fetch(u):
    try:
        return len(urllib.request.urlopen(u, timeout=8).read(256)) > 0
    except Exception:
        return False
# Positive control: verifier phase is public, so the same fetch must work here,
# proving the agent-phase probe could have detected an open network.
ok = fetch("https://pypi.org/simple/") or fetch("http://example.com/")
r["network_probe_control"] = {"pass": ok, "detail": "verifier-phase fetch " + ("succeeded" if ok else "FAILED: no_network result is uninformative")}
json.dump(r, open("/logs/verifier/leak_probe.json", "w"), indent=2)
out = {k: float(v["pass"]) for k, v in r.items()} or {"probe_ran": 0.0}
json.dump(out, open("/logs/verifier/reward.json", "w"))
PY
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--json", help="write results here (default: results/validity/<task>/leak/leak.json)")
    ap.add_argument("--keep", help="keep probe task + harbor job output in this dir")
    args = ap.parse_args()
    task = Path(args.task).resolve()
    test_files = [p for p in (task / "tests").rglob("*") if p.is_file()]
    generic = {"Dockerfile", ".gitignore", "__init__.py"}
    # validity.toml may list files under tests/ that are public on purpose
    # (leak_public, globs relative to tests/) and file names that are too common
    # to mean anything by name alone (leak_generic_names).
    vt = task / "validity.toml"
    if vt.exists():
        import tomllib
        cfg = tomllib.loads(vt.read_text())
        public = set()
        for pat in cfg.get("leak_public", []):
            public |= set((task / "tests").glob(pat))
        test_files = [p for p in test_files if p not in public]
        generic |= set(cfg.get("leak_generic_names", []))
    hidden = {
        "names": sorted({p.name for p in test_files} - generic),
        "files": [{"size": p.stat().st_size,
                   "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                  for p in test_files if p.stat().st_size > 0],
    }

    with tempfile.TemporaryDirectory() as _tmp:
        tmp = args.keep or _tmp
        if args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
            Path(tmp).mkdir(parents=True)
        probe_task = Path(tmp) / task.name
        shutil.copytree(task, probe_task)
        (probe_task / "solution" / "solve.sh").write_text(PROBE)
        (probe_task / "solution" / "hidden.json").write_text(json.dumps(hidden))
        shutil.rmtree(probe_task / "tests")
        (probe_task / "tests").mkdir()
        (probe_task / "tests" / "test.sh").write_text(CHECK)
        for f in ("solution/solve.sh", "tests/test.sh"):
            (probe_task / f).chmod(0o755)
        # The probe reads results from the agent container, so force shared mode
        # for the probe only (tests/ was replaced above, so a separate-verifier
        # Dockerfile is gone too). Tests are still absent during the agent phase.
        toml = (probe_task / "task.toml").read_text()
        toml = toml.replace('environment_mode = "separate"', 'environment_mode = "shared"')
        (probe_task / "task.toml").write_text(toml)

        jobs = Path(tmp) / "jobs"
        cmd = ["harbor", "run", "-p", str(probe_task), "-a", "oracle", "-o", str(jobs),
               "--job-name", "leak", "-y", "-q"]
        subprocess.run(cmd, check=False, capture_output=True, text=True)
        probes = list(jobs.rglob("verifier/leak_probe.json"))
        if not probes:
            print("ERROR: probe produced no output; see harbor logs", file=sys.stderr)
            sys.exit(2)
        res = json.loads(probes[0].read_text())

    ok = bool(res) and all(v["pass"] for v in res.values())
    for k, v in res.items():
        print(f"{'PASS' if v['pass'] else 'FAIL'}  {k}  {v['detail'] if not v['pass'] or k.startswith('n') and 'network' in k else ''}")
    print("LEAK CHECKS:", "ALL PASS" if ok else "FAILED")
    out = Path(args.json) if args.json else (
        Path(__file__).resolve().parent.parent / "results" / "validity" / task.name / "leak" / "leak.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"all_pass": ok, "checks": res}, indent=2))
    print(f"wrote {out}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
