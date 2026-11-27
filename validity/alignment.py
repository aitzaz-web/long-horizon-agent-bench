"""Spec-test alignment: map every hidden test to the prompt sentence(s) that
require it, and flag tests with no matching sentence.

Convention: each test function's docstring has one or more lines
    Spec: <text copied verbatim from instruction.md>
Matching ignores differences in whitespace (markdown line wrapping).

Flags (these make the check FAIL):
  - a test with no Spec: line
  - a Spec: quote that does not occur in instruction.md

Also reported (informational): prompt sentences no test quotes from.

Usage: python validity/alignment.py tasks/<task> [--tests-glob 'tests/hidden/test_*.py']
"""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, load_validity_config  # noqa: E402


def norm(text):
    return ' '.join(text.split())


def spec_sentences(instruction):
    """Requirement-bearing sentences: prose and bullets, not headings/code."""
    body, in_code = [], False
    for line in instruction.splitlines():
        if line.strip().startswith('```'):
            in_code = not in_code
            continue
        if in_code or line.startswith('#') or not line.strip():
            body.append('\n')
            continue
        body.append(line)
    text = '\n'.join(body)
    chunks = re.split(r'\n\s*\n|\n(?=\s*[-*] )', text)
    sentences = []
    for chunk in chunks:
        chunk = norm(chunk.lstrip(' -*'))
        if not chunk:
            continue
        sentences += [s for s in re.split(r'(?<=[.:])\s+(?=[A-Z`(])', chunk)
                      if len(s) > 3]
    return sentences


def collect_tests(paths):
    tests = []
    for path in paths:
        tree = ast.parse(path.read_text())
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith('test_'):
                doc = ast.get_docstring(node) or ''
                quotes = [l.strip()[len('Spec:'):].strip()
                          for l in doc.splitlines()
                          if l.strip().startswith('Spec:')]
                tests.append({'file': path.name, 'test': node.name,
                              'quotes': quotes})
    return tests


def analyze(task, tests_glob):
    task = Path(task).resolve()
    instruction = (task / 'instruction.md').read_text()
    spec_norm = norm(instruction)
    paths = sorted(task.glob(tests_glob))
    tests = collect_tests(paths)
    flagged = []
    for t in tests:
        t['missing_quotes'] = [q for q in t['quotes'] if norm(q) not in spec_norm]
        t['ok'] = bool(t['quotes']) and not t['missing_quotes']
        if not t['ok']:
            flagged.append(t)
    grader = []
    try:
        cfg = load_validity_config(task)
    except FileNotFoundError:
        cfg = {}
    for g in cfg.get('grader_check', []):
        missing = [q for q in g['spec'] if norm(q) not in spec_norm]
        grader.append({'check': g['name'], 'quotes': g['spec'],
                       'missing_quotes': missing, 'ok': not missing})
        if missing:
            flagged.append({'file': 'validity.toml', 'test': g['name']})
    all_quotes = [norm(q) for t in tests for q in t['quotes']]
    all_quotes += [norm(q) for g in grader for q in g['quotes']]
    sentences = spec_sentences(instruction)
    covered, uncovered = [], []
    for s in sentences:
        hit = any(q in s or s in q for q in all_quotes if len(q) > 3)
        (covered if hit else uncovered).append(s)
    return {
        'task': task.name,
        'n_tests': len(tests),
        'n_flagged': len(flagged),
        'all_aligned': not flagged,
        'tests': tests,
        'grader_checks': grader,
        'flagged': [f"{t['file']}::{t['test']}" for t in flagged],
        'spec_sentences': len(sentences),
        'spec_sentences_covered': len(covered),
        'uncovered_sentences': uncovered,
    }


def to_markdown(res):
    lines = ['| Test | Milestone file | Prompt sentence(s) required | OK |',
             '|---|---|---|---|']
    for t in res['tests']:
        quotes = '<br>'.join(f'"{q}"' for q in t['quotes']) or '**(none)**'
        quotes = quotes.replace('|', '\\|')
        status = 'yes' if t['ok'] else '**FLAG**'
        lines.append(f"| `{t['test']}` | {t['file']} | {quotes} | {status} |")
    for g in res.get('grader_checks', []):
        quotes = '<br>'.join(f'"{q}"' for q in g['quotes']).replace('|', '\\|')
        status = 'yes' if g['ok'] else '**FLAG**'
        lines.append(f"| grader: {g['check']} | (grade.py) | {quotes} | {status} |")
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('task')
    ap.add_argument('--tests-glob', default='tests/hidden/test_*.py')
    ap.add_argument('--out')
    args = ap.parse_args()
    res = analyze(args.task, args.tests_glob)
    out = Path(args.out or ROOT / 'results' / 'validity' / Path(args.task).resolve().name / 'alignment')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'alignment.json').write_text(json.dumps(res, indent=2))
    (out / 'alignment.md').write_text(to_markdown(res) + '\n')
    print(f"{res['n_tests']} test functions, {res['n_flagged']} flagged")
    for f in res['flagged']:
        print('  FLAG', f)
    print(f"prompt sentences quoted by some test: "
          f"{res['spec_sentences_covered']}/{res['spec_sentences']}")
    print(f'wrote {out}/alignment.md and alignment.json')
    sys.exit(0 if res['all_aligned'] else 1)


if __name__ == '__main__':
    main()
