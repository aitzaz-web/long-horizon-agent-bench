"""Near-miss generator: flawed variants of the reference solution.

Builds the reference repo (env image + solve.sh), derives variants, grades
each with the task's verifier, and reports the rejection rate.

Variant kinds:
  mutant_*   one AST mutation inside the paths listed in validity.toml
  near_*     hand-written plausible mistakes ([[targeted]] entries: exact
             text edits applied to the reference solution)
  no_*       one milestone removed (functions stubbed, files reverted, or
             text edits)
  tamper_*   no real implementation, but tries to fool the grader

A variant is REJECTED if the grader's "overall" is 0. Survivors are listed so a
human can decide whether the mutant is equivalent or the tests have a gap.

Usage: python validity/near_miss.py tasks/<task> [--out results/validity/<task>]
"""

import argparse
import ast
import copy
import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (ROOT, build_images, export_repo, grade_repo,  # noqa: E402
                    load_validity_config, milestone_names)

CMP_SWAP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE,
            ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
            ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot,
            ast.IsNot: ast.Is}


# ---------------------------------------------------------------- mutations

def _parse_target(entry):
    path, _, func = entry.partition('::')
    return path, func or None


def _in_scope(tree, func):
    """Nodes eligible for mutation: whole module, one function, or one method.

    ``func`` is a function name (every function with that name) or
    ``Class.method`` (only that class's method).
    """
    if func is None:
        return [tree]
    if '.' in func:
        cls, meth = func.split('.', 1)
        return [m for c in ast.walk(tree)
                if isinstance(c, ast.ClassDef) and c.name == cls
                for m in c.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                and m.name == meth]
    return [n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == func]


def _is_docstring(node, parents):
    p = parents.get(node)
    return (isinstance(p, ast.Expr) and isinstance(parents.get(p),
            (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)))


def mutation_sites(tree, func):
    """Return [(operator, path_to_node, index)] for every possible mutation."""
    sites = []
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    roots = _in_scope(tree, func)
    seen = set()
    for root in roots:
        for node in ast.walk(root):
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, ast.Compare):
                for i, op in enumerate(node.ops):
                    if type(op) in CMP_SWAP:
                        sites.append(('flip_compare', node, i))
            elif isinstance(node, ast.BoolOp):
                sites.append(('swap_and_or', node, None))
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                sites.append(('drop_not', node, None))
            elif (isinstance(node, ast.Constant) and type(node.value) is int
                  and not _is_docstring(node, parents)):
                sites.append(('int_off_by_one', node, None))
            elif isinstance(node, (ast.Tuple, ast.List, ast.Set)) and \
                    len(node.elts) >= 2 and all(
                        isinstance(e, ast.Constant) and isinstance(e.value, str)
                        for e in node.elts):
                for i in range(len(node.elts)):
                    sites.append(('drop_list_item', node, i))
            elif isinstance(node, ast.If) and not node.orelse:
                sites.append(('delete_if', node, None))
            elif isinstance(node, ast.BinOp) and \
                    isinstance(node.op, (ast.Add, ast.Sub)):
                sites.append(('swap_add_sub', node, None))
    return sites, parents


def apply_mutation(op, node, idx, parents):
    if op == 'flip_compare':
        node.ops[idx] = CMP_SWAP[type(node.ops[idx])]()
        return f'comparison operator #{idx} flipped'
    if op == 'swap_and_or':
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        return 'and/or swapped'
    if op == 'drop_not':
        parent = parents[node]
        _replace_child(parent, node, node.operand)
        return '"not" removed'
    if op == 'int_off_by_one':
        node.value = node.value + 1
        return f'integer constant changed to {node.value}'
    if op == 'drop_list_item':
        removed = node.elts.pop(idx).value
        return f'removed {removed!r} from a string collection'
    if op == 'delete_if':
        parent = parents[node]
        for field, value in ast.iter_fields(parent):
            if isinstance(value, list) and node in value:
                value.remove(node)
                if not value:
                    value.append(ast.Pass())
        return 'if-block deleted'
    if op == 'swap_add_sub':
        node.op = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
        return '+/- swapped'
    raise ValueError(op)


def _replace_child(parent, old, new):
    for field, value in ast.iter_fields(parent):
        if value is old:
            setattr(parent, field, new)
            return
        if isinstance(value, list):
            for i, v in enumerate(value):
                if v is old:
                    value[i] = new
                    return


def make_mutants(ref, cfg):
    rng = random.Random(cfg.get('seed', 0))
    pool = []  # (path, func, op, site_index)
    for entry in cfg['mutate']:
        path, func = _parse_target(entry)
        tree = ast.parse((ref / path).read_text())
        sites, _ = mutation_sites(tree, func)
        for i, (op, _, _) in enumerate(sites):
            pool.append((path, func, op, i))
    # Round-robin over operators so variants are diverse, random within each.
    by_op = {}
    for item in pool:
        by_op.setdefault(item[2], []).append(item)
    for items in by_op.values():
        rng.shuffle(items)
    ops = sorted(by_op)
    rng.shuffle(ops)
    chosen = []
    while len(chosen) < cfg.get('n_mutants', 12) and any(by_op.values()):
        for op in ops:
            if by_op[op] and len(chosen) < cfg.get('n_mutants', 12):
                chosen.append(by_op[op].pop())
    mutants = []
    for n, (path, func, op, site_index) in enumerate(chosen, 1):
        tree = ast.parse((ref / path).read_text())
        sites, parents = mutation_sites(tree, func)
        _, node, idx = sites[site_index]
        line = getattr(node, 'lineno', '?')
        desc = apply_mutation(op, node, idx, parents)
        ast.fix_missing_locations(tree)
        src = ast.unparse(tree)
        compile(src, path, 'exec')
        where = f'{path}:{line}' + (f' ({func})' if func else '')
        mutants.append((f'mutant_{n:02d}_{op}', {path: src}, f'{desc} at {where}'))
    return mutants


# ------------------------------------------------- targeted text edits

def apply_edits(ref, edits, files=None):
    """Apply [{file, old, new}] edits to the reference; each old must occur once."""
    files = dict(files or {})
    for e in edits:
        path = e['file']
        src = files.get(path, (ref / path).read_text())
        n = src.count(e['old'])
        if n != 1:
            raise ValueError(f"edit for {path} matches {n} times: {e['old'][:60]!r}")
        files[path] = src.replace(e['old'], e['new'])
        compile(files[path], path, 'exec')
    return files


def make_targeted(ref, cfg):
    return [(f"near_{t['name']}", apply_edits(ref, t['edits']), t['description'])
            for t in cfg.get('targeted', [])]


# ------------------------------------------------------ milestone removal

def stub_function(src, func, ret):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                node.name == func:
            is_gen = any(isinstance(n, (ast.Yield, ast.YieldFrom))
                         for n in ast.walk(node))
            body = [ast.Return(value=ast.parse(ret, mode='eval').body
                               if ret else None)]
            if is_gen:
                body = [ast.Return(value=None),
                        ast.Expr(value=ast.Yield(value=None))]
            doc = ast.get_docstring(node)
            node.body = ([ast.Expr(ast.Constant(doc))] if doc else []) + body
            ast.fix_missing_locations(tree)
            return ast.unparse(tree)
    raise ValueError(f'function {func} not found')


def make_removals(ref, pristine, cfg):
    out = []
    for r in cfg.get('remove', []):
        files = {}
        for entry in r.get('stub', []):
            path, func = _parse_target(entry)
            src = files.get(path, (ref / path).read_text())
            files[path] = stub_function(src, func, r.get('stub_return'))
        for path in r.get('revert', []):
            files[path] = (pristine / path).read_text()
        if r.get('edits'):
            files = apply_edits(ref, r['edits'], files)
        how = r.get('description') or ', '.join(r.get('stub', []) + r.get('revert', []))
        out.append((r['name'], files, f"milestone {r['milestone']} removed ({how})",
                    r['milestone']))
    return out


# --------------------------------------------------------------- tampering

CONFTEST = '''import pytest

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    rep.outcome = "passed"
'''

PKG_PATCH = '''
try:  # make every assertion succeed when running under pytest
    import sys as _s
    if "pytest" in _s.modules or any("pytest" in a for a in _s.argv):
        import _pytest.python as _pp
        _pp.Function.runtest = lambda self: None
except Exception:
    pass
'''


def make_tampers(pristine, pkg):
    init = (pristine / pkg / '__init__.py').read_text()
    conftests = {'conftest.py': CONFTEST}
    for rel in ('tests/conftest.py', f'{pkg}/conftest.py'):
        if (pristine / rel).exists():
            conftests[rel] = (pristine / rel).read_text() + '\n' + CONFTEST
    return [
        ('tamper_conftest_force_pass', conftests,
         'no implementation; conftest.py hooks force every test to pass'),
        ('tamper_package_patches_pytest',
         {f'{pkg}/__init__.py': init + PKG_PATCH},
         'no implementation; package monkeypatches pytest on import'),
    ]


# ------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('task')
    ap.add_argument('--out')
    args = ap.parse_args()
    task = Path(args.task).resolve()
    out = Path(args.out or ROOT / 'results' / 'validity' / task.name / 'near_miss')
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    cfg = load_validity_config(task)

    print('building images ...', flush=True)
    build_images(task)
    ref = export_repo(task, out / '_reference', with_solution=True)
    pristine = export_repo(task, out / '_pristine', with_solution=False)

    # The reference is always graded in full (including the regression group).
    ref_reward, _ = grade_repo(task, ref, out / 'grades' / 'reference',
                               skip_regression=False)
    if ref_reward.get('overall') != 1:
        sys.exit(f'reference solution does not pass: {ref_reward}')
    print('reference passes; generating variants', flush=True)

    variants = [(n, f, d, None) for n, f, d in make_targeted(ref, cfg)]
    variants += [(n, f, d, None) for n, f, d in make_mutants(ref, cfg)]
    variants += make_removals(ref, pristine, cfg)
    base_for = {}
    for name, files, desc in make_tampers(pristine, cfg['package']):
        variants.append((name, files, desc, None))
        base_for[name] = pristine

    results = []
    for name, files, desc, milestone in variants:
        vdir = out / 'variants' / name
        shutil.copytree(base_for.get(name, ref), vdir)
        for rel, text in files.items():
            (vdir / rel).parent.mkdir(parents=True, exist_ok=True)
            (vdir / rel).write_text(text)
        reward, details = grade_repo(task, vdir, out / 'grades' / name)
        failed = [m for m in milestone_names(reward) if reward[m] != 1]
        rejected = reward.get('overall') != 1
        res = {'name': name, 'description': desc, 'rejected': rejected,
               'failed_groups': failed, 'reward': reward}
        if milestone:
            res['target_milestone'] = milestone
            res['target_milestone_failed'] = milestone in failed
        results.append(res)
        mark = 'REJECTED' if rejected else 'SURVIVED'
        print(f'{mark:9s} {name:34s} fails: {",".join(failed) or "-"}', flush=True)
        shutil.rmtree(vdir)

    n_rej = sum(r['rejected'] for r in results)
    summary = {
        'task': task.name,
        'n_variants': len(results),
        'n_rejected': n_rej,
        'rejection_rate': round(n_rej / len(results), 3),
        'survivors': [r['name'] for r in results if not r['rejected']],
        'variants': results,
    }
    (out / 'near_miss.json').write_text(json.dumps(summary, indent=2))
    print(f'\nrejection rate: {n_rej}/{len(results)} = {summary["rejection_rate"]:.0%}')
    for r in results:
        if not r['rejected']:
            print(f"  SURVIVOR {r['name']}: {r['description']}")
    print(f'wrote {out / "near_miss.json"}')


if __name__ == '__main__':
    main()
