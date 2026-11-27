"""Generate a semantically equivalent rewrite of the sqlparse package (host only).

  python rewrite.py SRC_PKG_DIR DEST_PKG_DIR

Transformations (all behaviour-preserving for code that uses the public API):
  1. Private names renamed: every identifier starting with "_" (not dunder)
     that is defined in the package, plus the top-level helper functions of the
     internal modules engine/grouping.py and utils.py, get a "_rw" suffix
     everywhere (definitions, references, attributes, keyword arguments,
     import lists). Names that also appear as string literals in the package
     (getattr-style uses) are left alone.
  2. Functions reordered: runs of consecutive undecorated top-level functions,
     and of undecorated methods in a class, are reversed.
  3. Every function body gets an unused local (`_rw_unused = None`) as its first
     statement, so the bytecode of every function changes.
  4. Reformatted: each module is regenerated with ast.unparse (comments
     dropped, quoting and line structure normalised, all line numbers move).
Writes rewrite_map.json next to DEST with the rename map and exclusions.
"""

import ast
import json
import sys
from pathlib import Path

INTERNAL_HELPER_MODULES = ('engine/grouping.py', 'utils.py')
SUFFIX = '_rw'


def modules(pkg):
    return sorted(p for p in pkg.rglob('*.py'))


def collect(pkg):
    defined, strings = set(), set()
    for path in modules(pkg):
        tree = ast.parse(path.read_text())
        rel = path.relative_to(pkg).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                defined.add(node.id)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                defined.add(node.attr)
            elif isinstance(node, ast.arg):
                defined.add(node.arg)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.add(node.value)
        if rel in INTERNAL_HELPER_MODULES:
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    defined.add('helper:' + node.name)
    private = {n for n in defined if n.startswith('_') and not
               (n.startswith('__') and n.endswith('__')) and not n.startswith('helper:')}
    helpers = {n[len('helper:'):] for n in defined if n.startswith('helper:')}
    # A helper name that is also an attribute of something other than its own
    # module (e.g. `group` in `match.group()`) cannot be renamed globally.
    foreign_attrs = set()
    for path in modules(pkg):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Attribute) and not (
                    isinstance(node.value, ast.Name) and node.value.id in ('grouping', 'utils')):
                foreign_attrs.add(node.attr)
    cands = private | helpers
    # string-built dispatch such as getattr(self, '_process_' + name)
    prefixes = {s for s in strings if len(s) >= 3 and s.endswith('_') and s.isidentifier()}
    excluded = sorted(n for n in cands if n in strings or (n in helpers and n in foreign_attrs)
                      or any(n.startswith(p) for p in prefixes))
    return {n: n + SUFFIX for n in sorted(cands - set(excluded))}, excluded


class Renamer(ast.NodeTransformer):
    def __init__(self, mapping):
        self.m = mapping

    def _r(self, name):
        return self.m.get(name, name)

    def visit_Name(self, node):
        node.id = self._r(node.id)
        return node

    def visit_Attribute(self, node):
        self.generic_visit(node)
        node.attr = self._r(node.attr)
        return node

    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        node.name = self._r(node.name)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.generic_visit(node)
        node.name = self._r(node.name)
        return node

    def visit_arg(self, node):
        node.arg = self._r(node.arg)
        return node

    def visit_keyword(self, node):
        self.generic_visit(node)
        if node.arg:
            node.arg = self._r(node.arg)
        return node

    def visit_alias(self, node):
        node.name = '.'.join(self._r(p) for p in node.name.split('.'))
        if node.asname:
            node.asname = self._r(node.asname)
        return node

    def visit_Global(self, node):
        node.names = [self._r(n) for n in node.names]
        return node

    visit_Nonlocal = visit_Global


def reverse_runs(body):
    out, run = [], []
    def flush():
        out.extend(reversed(run))
        run.clear()
    names = [n.name for n in body if isinstance(n, ast.FunctionDef)]
    for node in body:
        movable = (isinstance(node, ast.FunctionDef) and not node.decorator_list
                   and names.count(node.name) == 1)
        if movable:
            run.append(node)
        else:
            flush()
            out.append(node)
    flush()
    return out


def add_unused_local(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stmt = ast.Assign(targets=[ast.Name(id='_rw_unused', ctx=ast.Store())],
                              value=ast.Constant(value=None))
            body = node.body
            at = 1 if (body and isinstance(body[0], ast.Expr) and
                       isinstance(getattr(body[0], 'value', None), ast.Constant) and
                       isinstance(body[0].value.value, str)) else 0
            body.insert(at, stmt)


def rewrite(src_pkg, dest_pkg):
    mapping, excluded = collect(src_pkg)
    for path in modules(src_pkg):
        rel = path.relative_to(src_pkg)
        tree = ast.parse(path.read_text())
        tree = Renamer(mapping).visit(tree)
        tree.body = reverse_runs(tree.body)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                node.body = reverse_runs(node.body)
        add_unused_local(tree)
        ast.fix_missing_locations(tree)
        out = ast.unparse(tree) + '\n'
        compile(out, str(rel), 'exec')
        (dest_pkg / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest_pkg / rel).write_text(out)
    (dest_pkg.parent / 'rewrite_map.json').write_text(
        json.dumps({'renamed': mapping, 'excluded_string_literal': excluded}, indent=1))
    return mapping, excluded


if __name__ == '__main__':
    m, ex = rewrite(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f'renamed {len(m)} names, excluded {len(ex)}: {ex}')
