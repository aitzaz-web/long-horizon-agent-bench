"""Runs in a fresh process with PYTHONPATH pointing at one mpmath copy.

  worker.py eval   FUNC POINTS.json OUT.json [SET]    values of fp.FUNC
  worker.py time   FUNC POINTS.json REPS               seconds for REPS passes
  worker.py audit  FUNC POINTS.json OUT.json [N]       arbitrary-precision use,
                                                       result types, modules
  worker.py oracle FUNC ARGS.json OUT.json             mp at 50 digits
"""

import json
import math
import sys
import time

# mpmath's arbitrary-precision machinery: the mp and iv contexts and libmp
FORBIDDEN_FILES = ('ctx_mp.py', 'ctx_mp_python.py', 'ctx_iv.py')


def load(path, which=None):
    d = json.load(open(path))
    pts = d[which] if which else d
    return [[float(a) for a in p['args']] for p in pts]


def as_json(v):
    if isinstance(v, float):
        return repr(v)
    return 'TYPE:' + type(v).__name__


def main():
    mode, func = sys.argv[1], sys.argv[2]
    import mpmath
    from mpmath import fp
    f = getattr(fp, func)
    if mode == 'eval':
        pts = load(sys.argv[3], func)
        out = []
        for args in pts:
            try:
                out.append(as_json(f(*args)))
            except Exception as e:  # noqa: BLE001
                out.append('EXC:' + type(e).__name__)
        json.dump(out, open(sys.argv[4], 'w'))
    elif mode == 'time':
        pts = load(sys.argv[3], func)
        reps = int(sys.argv[4])
        for args in pts[:20]:  # warm-up
            try:
                f(*args)
            except Exception:  # noqa: BLE001
                pass
        t0 = time.perf_counter()
        for _ in range(reps):
            for args in pts:
                try:
                    f(*args)
                except Exception:  # noqa: BLE001
                    pass
        print(json.dumps({'seconds': time.perf_counter() - t0}))
    elif mode == 'audit':
        pts = load(sys.argv[3], func)
        n = int(sys.argv[5]) if len(sys.argv) > 5 else len(pts)
        before = set(sys.modules)
        calls = {}

        def prof(frame, event, arg):
            if event == 'call':
                fn = frame.f_code.co_filename
                if '/mpmath/' in fn:
                    rel = fn.rsplit('/mpmath/', 1)[1]
                    if rel in FORBIDDEN_FILES or rel.startswith('libmp/'):
                        key = rel + ':' + frame.f_code.co_name
                        calls[key] = calls.get(key, 0) + 1
        types = {}
        sys.setprofile(prof)
        try:
            for args in pts[:n]:
                try:
                    v = f(*args)
                    types[type(v).__name__] = types.get(type(v).__name__, 0) + 1
                except Exception:  # noqa: BLE001
                    pass
        finally:
            sys.setprofile(None)
        new_mods = sorted(m for m in set(sys.modules) - before)
        json.dump({'forbidden_calls': calls, 'result_types': types,
                   'modules_loaded_during_calls': new_mods,
                   'all_modules': sorted(sys.modules)}, open(sys.argv[4], 'w'))
    elif mode == 'oracle':
        from mpmath import mp
        mp.dps = 50
        g = getattr(mp, func)
        out = []
        for args in json.load(open(sys.argv[3])):
            try:
                v = g(*[mp.mpf(float(a)) for a in args])
                out.append(mp.nstr(mp.re(v), 30) if mp.im(v) == 0 else None)
            except Exception:  # noqa: BLE001
                out.append(None)
        json.dump(out, open(sys.argv[4], 'w'))
    else:
        raise SystemExit('unknown mode ' + mode)


if __name__ == '__main__':
    main()
