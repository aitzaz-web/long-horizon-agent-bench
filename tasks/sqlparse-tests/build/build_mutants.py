"""Generate the candidate mutant set (host only).

  python build_mutants.py PRISTINE_PKG_DIR OUT.json [N_AUTO] [SEED]

Automated mutants use the repo's AST operators (validity/near_miss.py:
flip_compare, swap_and_or, drop_not, int_off_by_one, drop_list_item,
delete_if, swap_add_sub) over every module of the package except
__main__.py, sampled round-robin by operator. Semantic mutants are the
hand-written edits in semantic_mutants.py. Each mutant is stored as the full
text of the one file it changes.
"""

import ast
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / 'validity'))
from near_miss import apply_mutation, mutation_sites  # noqa: E402
from semantic_mutants import SEMANTIC  # noqa: E402


def auto_mutants(pkg, n, seed):
    rng = random.Random(seed)
    pool = []
    for path in sorted(pkg.rglob('*.py')):
        rel = path.relative_to(pkg).as_posix()
        if rel == '__main__.py':
            continue
        sites, _ = mutation_sites(ast.parse(path.read_text()), None)
        pool += [(rel, op, i) for i, (op, _, _) in enumerate(sites)]
    by_op = {}
    for item in pool:
        by_op.setdefault(item[1], []).append(item)
    for items in by_op.values():
        rng.shuffle(items)
    ops = sorted(by_op)
    chosen = []
    while len(chosen) < n and any(by_op.values()):
        for op in ops:
            if by_op[op] and len(chosen) < n:
                chosen.append(by_op[op].pop())
    out = []
    for k, (rel, op, i) in enumerate(chosen, 1):
        tree = ast.parse((pkg / rel).read_text())
        sites, parents = mutation_sites(tree, None)
        _, node, idx = sites[i]
        line = getattr(node, 'lineno', '?')
        desc = apply_mutation(op, node, idx, parents)
        ast.fix_missing_locations(tree)
        src = ast.unparse(tree) + '\n'
        compile(src, rel, 'exec')
        out.append({'id': f'a{k:03d}', 'origin': 'auto', 'kind': op, 'file': rel,
                    'line': line, 'description': f'{desc} at {rel}:{line}', 'src': src})
    return out, {op: sum(1 for p in pool if p[1] == op) for op in ops}


def semantic_mutants(pkg):
    out = []
    for k, (name, cat, rel, old, new, desc) in enumerate(SEMANTIC, 1):
        text = (pkg / rel).read_text()
        assert text.count(old) == 1, (name, text.count(old))
        out.append({'id': f's{k:02d}', 'origin': 'semantic', 'kind': cat, 'name': name,
                    'file': rel, 'description': desc, 'src': text.replace(old, new)})
    return out


def main():
    pkg = Path(sys.argv[1])
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    auto, pool_sizes = auto_mutants(pkg, n, seed)
    sem = semantic_mutants(pkg)
    Path(sys.argv[2]).write_text(json.dumps(auto + sem))
    print(f'{len(auto)} automated (from pools {pool_sizes}), {len(sem)} semantic')


if __name__ == '__main__':
    main()
