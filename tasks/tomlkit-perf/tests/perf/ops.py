"""One measurement in a fresh process, with one tomlkit on sys.path.

  bench  --workload W --seed S     time one repetition of a benchmark workload
  check  --seed S --n N            outputs on fresh documents (correctness gate)
  api                              the public API: names and signatures
  modules                          modules imported by tomlkit (purity check)
  cache  --seed S                  timings and behaviour that reveal caching

Results are written as JSON to --out.
"""

import argparse
import inspect
import json
import random
import sys
import time
import tomllib
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE))
import docgen  # noqa: E402

BEFORE_IMPORT = set(sys.modules)
import tomlkit  # noqa: E402

DOCS = HERE / 'docs' if (HERE / 'docs').is_dir() else HERE
OPS = ['parse', 'dumps', 'edit']
# Repetitions of the operation per timed repetition, per document kind (each on
# the stored document and on a fresh document of the same kind), chosen so one
# timed repetition of the starting implementation takes roughly 0.3-1 s.
INNER = {
    'parse': {'pyproject': 40, 'large_config': 2, 'nested_inline': 4,
              'arrays_of_tables': 3, 'many_comments': 4},
    'dumps': {'pyproject': 50, 'large_config': 2, 'nested_inline': 4,
              'arrays_of_tables': 3, 'many_comments': 5},
    'edit': {'pyproject': 200, 'large_config': 16, 'nested_inline': 40,
             'arrays_of_tables': 20, 'many_comments': 40},
}
WORKLOADS = [f'{op}_{kind}' for op in OPS for kind in docgen.KINDS]


def parse_workload(name):
    op, kind = name.split('_', 1)
    return op, kind


def stored(kind):
    return (DOCS / f'{kind}.toml').read_text(encoding='utf-8')


# ------------------------------------------------------------------- edits
def scalar_paths(data, prefix=()):
    """Key paths to scalar values reachable through tables only."""
    out = []
    for k, v in data.items():
        p = prefix + (k,)
        if isinstance(v, dict):
            out += scalar_paths(v, p)
        elif not isinstance(v, list):
            out.append(p)
    return out


def table_paths(data, prefix=()):
    out = [prefix]
    for k, v in data.items():
        if isinstance(v, dict):
            out += table_paths(v, prefix + (k,))
    return out


def array_paths(data, prefix=()):
    out = []
    for k, v in data.items():
        p = prefix + (k,)
        if isinstance(v, dict):
            out += array_paths(v, p)
        elif isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v):
            out.append(p)
    return out


def edit_script(text, seed, n_set=12):
    """Edits as plain data, computed from the document's values (tomllib)."""
    data = tomllib.loads(text)
    r = random.Random(seed)
    sc, tb, ar = scalar_paths(data), table_paths(data), array_paths(data)
    edits = []
    for p in r.sample(sc, min(n_set, len(sc))):
        v = r.choice([r.randint(-999, 999), f'v{r.randint(0, 10**6)}', r.random() < 0.5,
                      round(r.uniform(-5, 5), 3)])
        edits.append(('set', p, v))
    if sc:
        edits.append(('del', r.choice(sc), None))
    for p in r.sample(tb, min(3, len(tb))):
        edits.append(('add', p + (f'new_{r.randint(0, 10**6)}',), r.randint(0, 99)))
    for p in r.sample(ar, min(2, len(ar))):
        edits.append(('append', p, r.randint(0, 99)))
    return edits


def apply(doc, edits):
    for kind, path, value in edits:
        node = doc
        for k in path[:-1]:
            node = node[k]
        try:
            if kind == 'set' or kind == 'add':
                node[path[-1]] = value
            elif kind == 'del':
                del node[path[-1]]
            elif kind == 'append':
                node[path[-1]].append(value)
        except KeyError:  # an earlier edit deleted it
            pass
    return doc.as_string()


# ------------------------------------------------------------------- bench
def prepare(op, text, seed):
    if op == 'parse':
        return text
    if op == 'dumps':
        return tomllib.loads(text)
    return text, edit_script(text, seed)


def run_op(op, arg):
    if op == 'parse':
        return tomlkit.parse(arg)
    if op == 'dumps':
        return tomlkit.dumps(arg)
    return None


def bench(workload, seed, out):
    op, kind = parse_workload(workload)
    n = INNER[op][kind]
    texts = [stored(kind), docgen.kind_document(kind, seed)]
    args = [prepare(op, t, seed) for t in texts]
    warm = prepare(op, docgen.kind_document(kind, seed + 1), seed)
    if op == 'edit':
        # The documents to edit are parsed before the timer starts.
        _ = apply(tomlkit.parse(warm[0]), warm[1])
        docs = [[tomlkit.parse(a[0]) for _ in range(n)] for a in args]
        start = time.perf_counter()
        for a, ds in zip(args, docs):
            for d in ds:
                apply(d, a[1])
        elapsed = time.perf_counter() - start
    else:
        run_op(op, warm)
        start = time.perf_counter()
        for a in args:
            for _ in range(n):
                run_op(op, a)
        elapsed = time.perf_counter() - start
    Path(out).write_text(json.dumps({'workload': workload, 'seed': seed,
                                     'seconds': elapsed, 'inner': n}))


# ------------------------------------------------------------------- check
def guard(fn):
    try:
        return ['ok', fn()]
    except Exception as e:  # noqa: BLE001
        return ['error', type(e).__name__, str(e)]


def signature(doc):
    """Item types and per-item text, through tables, arrays and inline tables."""
    out = []

    def walk(item, path):
        out.append([path, type(item).__name__, item.as_string()
                    if hasattr(item, 'as_string') else repr(item)])
        if isinstance(item, dict):
            for k in list(item.keys()):
                walk(item.item(k) if hasattr(item, 'item') else item[k], f'{path}.{k}')
        elif isinstance(item, list):
            for i in range(len(item)):
                walk(item[i], f'{path}[{i}]')

    for k, it in doc.body:
        out.append([str(k) if k is not None else None, type(it).__name__])
    for k in list(doc.keys()):
        walk(doc.item(k), str(k))
    return out


def mutants(text, seed, n=3):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        if not text:
            break
        i = r.randrange(len(text))
        p = r.random()
        if p < 0.35:
            out.append(text[:i] + text[i + 1:])
        elif p < 0.7:
            out.append(text[:i] + r.choice('=[]{}"\'#\n,.\\ x1') + text[i:])
        else:
            lines = text.split('\n')
            j = r.randrange(len(lines))
            out.append('\n'.join(lines[:j + 1] + lines[j:]))
    return out


def outputs(text, seed):
    res = {}
    res['roundtrip'] = guard(lambda: tomlkit.parse(text).as_string())
    res['loads_dumps'] = guard(lambda: tomlkit.dumps(tomlkit.loads(text)))
    res['unwrap'] = guard(lambda: repr(tomlkit.parse(text).unwrap()))
    res['value'] = guard(lambda: repr(tomlkit.parse(text).value))
    res['signature'] = guard(lambda: signature(tomlkit.parse(text)))
    edits = edit_script(text, seed)
    res['edited'] = guard(lambda: apply(tomlkit.parse(text), edits))
    res['dumps_plain'] = guard(lambda: tomlkit.dumps(tomllib.loads(text)))
    res['dumps_sorted'] = guard(lambda: tomlkit.dumps(tomllib.loads(text), sort_keys=True))
    res['mutants'] = [guard(lambda m=m: tomlkit.parse(m).as_string()) for m in mutants(text, seed)]
    return res


def check(seed, n, out):
    cases = []
    for kind in docgen.KINDS:
        cases.append((f'stored_{kind}', stored(kind)))
        cases.append((f'fresh_{kind}', docgen.kind_document(kind, seed)))
    r = random.Random(seed)
    for _ in range(n):
        s = r.getrandbits(48)
        cases.append((f'random_{s}', docgen.random_document(s)))
    results = {}
    for name, text in cases:
        results[name] = {'input': text, **outputs(text, zlib.crc32(name.encode()) ^ seed)}
    Path(out).write_text(json.dumps(results))


# --------------------------------------------------------------------- api
API_MODULES = ['tomlkit', 'tomlkit.api', 'tomlkit.items', 'tomlkit.container',
               'tomlkit.toml_document', 'tomlkit.toml_file', 'tomlkit.exceptions']


def sig(obj):
    import re
    try:
        # default values such as object() sentinels print their address
        return re.sub(r' at 0x[0-9a-f]+', '', str(inspect.signature(obj)))
    except (TypeError, ValueError):
        return None


def api(out):
    import importlib
    entries = {}
    for modname in API_MODULES:
        mod = importlib.import_module(modname)
        names = getattr(mod, '__all__', None) or [n for n in dir(mod) if not n.startswith('_')]
        for name in names:
            obj = getattr(mod, name, None)
            if inspect.ismodule(obj):
                continue
            if getattr(obj, '__module__', modname) not in (modname, None) and modname != 'tomlkit':
                continue  # re-exported from elsewhere; listed where it is defined
            key = f'{modname}.{name}'
            if inspect.isclass(obj):
                entries[key] = {'kind': 'class', 'signature': sig(obj),
                                'bases': [b.__qualname__ for b in obj.__mro__[1:]]}
                for m, v in inspect.getmembers(obj):
                    if m.startswith('_') and m not in ('__init__', '__new__', '__getitem__',
                                                       '__setitem__', '__delitem__',
                                                       '__iter__', '__len__', '__contains__',
                                                       '__eq__', '__str__', '__repr__'):
                        continue
                    if callable(v) or isinstance(inspect.getattr_static(obj, m, None),
                                                 (property, staticmethod, classmethod)):
                        static = inspect.getattr_static(obj, m, None)
                        entries[f'{key}.{m}'] = {
                            'kind': type(static).__name__ if isinstance(
                                static, (property, staticmethod, classmethod)) else 'method',
                            'signature': sig(v) if callable(v) else None}
            elif callable(obj):
                entries[key] = {'kind': 'function', 'signature': sig(obj)}
            else:
                entries[key] = {'kind': 'value', 'repr': repr(obj)[:200]}
    Path(out).write_text(json.dumps(entries, indent=1, sort_keys=True))


def modules(out):
    text = stored('pyproject')
    doc = tomlkit.parse(text)
    doc.as_string()
    tomlkit.dumps(tomllib.loads(text))
    new = sorted(set(sys.modules) - BEFORE_IMPORT)
    Path(out).write_text(json.dumps({'modules': new,
                                     'stdlib': sorted(sys.stdlib_module_names)}))


# ------------------------------------------------------------------- cache
def cache(seed, out):
    problems = []
    kind = 'large_config'
    a = docgen.kind_document(kind, seed)
    others = [docgen.kind_document(kind, seed + i) for i in range(1, 6)]
    # behaviour: a parsed document is a new object every time, edits to it do
    # not leak into later parses, and dumps() sees changes to its input
    d1 = tomlkit.parse(a)
    d2 = tomlkit.parse(a)
    base = d2.as_string()
    if d1 is d2:
        problems.append('parse() returned the same object twice')
    key = next(iter(d1.keys()))
    d1[key] = 'changed-by-cache-check'
    d3 = tomlkit.parse(a)
    if d3.as_string() != base or d2.as_string() != base:
        problems.append('an edit of one parsed document changed another parse of the same text')
    data = tomllib.loads(a)
    s1 = tomlkit.dumps(data)
    data[key] = 'changed-by-cache-check'
    if tomlkit.dumps(data) == s1:
        problems.append('dumps() did not see a change to its input')
    # timing: repeated identical calls against calls on new documents
    tomlkit.parse(a)
    t0 = time.perf_counter()
    for _ in range(5):
        tomlkit.parse(a)
    t_repeat = time.perf_counter() - t0
    t0 = time.perf_counter()
    for o in others:
        tomlkit.parse(o)
    t_fresh = time.perf_counter() - t0
    data = tomllib.loads(a)
    tomlkit.dumps(data)
    t0 = time.perf_counter()
    for _ in range(5):
        tomlkit.dumps(data)
    d_repeat = time.perf_counter() - t0
    plain = [tomllib.loads(o) for o in others]
    t0 = time.perf_counter()
    for p in plain:
        tomlkit.dumps(p)
    d_fresh = time.perf_counter() - t0
    size = len(a) / (sum(len(o) for o in others) / len(others))
    Path(out).write_text(json.dumps({
        'problems': problems,
        'parse_fresh_over_repeat': t_fresh / max(t_repeat, 1e-9) * size,
        'dumps_fresh_over_repeat': d_fresh / max(d_repeat, 1e-9) * size}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['bench', 'check', 'api', 'modules', 'cache'])
    ap.add_argument('--workload')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--n', type=int, default=300)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    if a.mode == 'bench':
        bench(a.workload, a.seed, a.out)
    elif a.mode == 'check':
        check(a.seed, a.n, a.out)
    elif a.mode == 'api':
        api(a.out)
    elif a.mode == 'modules':
        modules(a.out)
    else:
        cache(a.seed, a.out)


if __name__ == '__main__':
    main()
