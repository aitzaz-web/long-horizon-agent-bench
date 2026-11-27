"""Random valid TOML documents, for the benchmark and the correctness gate.

  kind_document(kind, seed)  one document of a benchmark kind (pyproject,
                             large_config, nested_inline, arrays_of_tables,
                             many_comments); the stored benchmark documents
                             are kind_document(kind, 0)
  random_document(seed)      a document mixing every TOML feature, of random
                             size, for the gate

Every document is checked with the standard library's tomllib; a generated
document that tomllib rejects is regenerated with the next sub-seed.
Only the standard library is used, so the same file runs with either
implementation.
"""

import random
import string
import tomllib

KINDS = ['pyproject', 'large_config', 'nested_inline', 'arrays_of_tables',
         'many_comments']

WORDS = ('alpha beta gamma delta server client port host path name value level '
         'cache timeout retry limit mode debug token region zone queue worker '
         'build test docs lint release version author license source target').split()


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)

    # ------------------------------------------------------------- pieces
    def token(self, n=6):
        return ''.join(self.r.choice('abcdef0123456789') for _ in range(n))

    def bare_key(self):
        r = self.r
        w = r.choice(WORDS)
        if r.random() < 0.6:
            w += r.choice(['_', '-', '']) + (r.choice(WORDS) if r.random() < 0.5 else self.token(4))
        return w

    def key(self, used):
        r = self.r
        for _ in range(100):
            k = self.bare_key()
            p = r.random()
            if p < 0.08:
                text, name = f'"{k} {self.token(3)}"', f'{k} {self.token(3)}'
                text = f'"{name}"'
            elif p < 0.12:
                name = f'{k}.{self.token(2)}'
                text = f"'{name}'"
            elif p < 0.14:
                name = f'{k}é{self.token(2)}'
                text = f'"{name}"'
            else:
                name, text = k, k
            if name not in used:
                used.add(name)
                return text
        name = f'k{self.token(10)}'
        used.add(name)
        return name

    def basic_string(self):
        r = self.r
        parts = []
        for _ in range(r.randint(0, 6)):
            p = r.random()
            if p < 0.6:
                parts.append(r.choice(WORDS))
            elif p < 0.7:
                parts.append(r.choice(['\\n', '\\t', '\\"', '\\\\', '\\u00e9', '\\U0001F600', '\\b', '\\r', '\\f']))
            elif p < 0.8:
                parts.append(r.choice(['é', 'ü', 'ß', '中文', '😀', 'Ω']))
            elif p < 0.9:
                parts.append(self.token(8))
            else:
                parts.append(r.choice(['/', ':', '.', '#', "'", '=', '[', ']', '{', '}', ',']))
        return '"' + r.choice([' ', '', '-', '/']).join(parts) + '"'

    def literal_string(self):
        r = self.r
        s = r.choice([' ', '\\', '/', '-']).join(r.choice(WORDS + [self.token(5), 'C:\\x', '"q"'])
                                                  for _ in range(r.randint(0, 5)))
        return f"'{s}'"

    def ml_basic(self):
        r = self.r
        lines = [' '.join(r.choice(WORDS) for _ in range(r.randint(0, 6)))
                 for _ in range(r.randint(1, 4))]
        if len(lines) > 1 and r.random() < 0.3:
            lines[0] = lines[0] + ' \\'
        body = '\n'.join(lines)
        if r.random() < 0.3:
            body = body.replace('a', '\\"', 1)
        if body.endswith(('\\', '"')):
            body += ' x'
        start = '"""\n' if r.random() < 0.5 else '"""'
        return start + body + '"""'

    def ml_literal(self):
        r = self.r
        body = '\n'.join(' '.join(r.choice(WORDS + ['\\d+', "''"]) for _ in range(r.randint(0, 5)))
                         for _ in range(r.randint(1, 3)))
        body = 'x' + body + 'x'
        return "'''" + ('\n' if r.random() < 0.5 else '') + body + "'''"

    def integer(self):
        r = self.r
        p = r.random()
        if p < 0.5:
            return str(r.randint(-10**6, 10**6))
        if p < 0.6:
            v = r.randint(1000, 10**9)
            s = f'{v:,}'.replace(',', '_')
            return s if r.random() < 0.7 else '+' + s
        if p < 0.7:
            return '0x' + r.choice(['DEAD_BEEF', 'ff', '1A2b', '0'])
        if p < 0.8:
            return '0o' + r.choice(['755', '0', '1_234'])
        if p < 0.9:
            return '0b' + r.choice(['1010', '0', '1_0000_0001'])
        return r.choice(['0', '+0', '-0', '9223372036854775807', '-9223372036854775808'])

    def floating(self):
        r = self.r
        p = r.random()
        if p < 0.5:
            return repr(round(r.uniform(-1e4, 1e4), r.randint(0, 6)))
        if p < 0.65:
            return f'{r.randint(1, 9)}.{r.randint(0, 99)}e{r.choice(["", "+", "-"])}{r.randint(0, 30)}'
        if p < 0.75:
            return f'{r.randint(1, 9)}E{r.randint(-10, 10)}'
        if p < 0.85:
            return r.choice(['inf', '+inf', '-inf', 'nan', '+nan', '-nan'])
        return r.choice(['1_000.000_1', '-0.0', '+0.0', '3.141_592_653', '6.022e23'])

    def datetime(self):
        r = self.r
        y, mo, d = r.randint(1900, 2100), r.randint(1, 12), r.randint(1, 28)
        h, mi, s = r.randint(0, 23), r.randint(0, 59), r.randint(0, 59)
        date = f'{y:04d}-{mo:02d}-{d:02d}'
        time = f'{h:02d}:{mi:02d}:{s:02d}'
        if r.random() < 0.3:
            time += '.' + ''.join(r.choice(string.digits) for _ in range(r.randint(1, 6)))
        p = r.random()
        if p < 0.3:
            return date + r.choice(['T', ' ', 't']) + time + r.choice(['Z', 'z', '+05:30', '-08:00', '+00:00'])
        if p < 0.55:
            return date + 'T' + time
        if p < 0.8:
            return date
        return time

    def scalar(self, datetimes=True):
        # tomlkit drops the whitespace after a date-time inside an array or an
        # inline table, so those documents would not round-trip with the
        # starting implementation; date-times appear only as key values.
        r = self.r
        return r.choices(
            [self.basic_string, self.literal_string, self.ml_basic, self.ml_literal,
             self.integer, self.floating, lambda: r.choice(['true', 'false']),
             self.datetime],
            weights=[30, 10, 3, 2, 20, 10, 8, 8 if datetimes else 0])[0]()

    def array(self, depth):
        r = self.r
        n = r.randint(0, 6)
        kind = r.random()
        items = []
        for _ in range(n):
            if depth < 2 and r.random() < 0.15:
                items.append(self.array(depth + 1))
            elif depth < 2 and r.random() < 0.1:
                items.append(self.inline_table(depth + 1))
            elif kind < 0.6:
                items.append(self.scalar(datetimes=False))
            else:
                items.append(self.basic_string() if kind < 0.8 else self.integer())
        if r.random() < 0.3 and items:
            ind = r.choice(['  ', '    ', '\t'])
            body = ''
            for it in items:
                body += '\n' + ind + it + ','
                if r.random() < 0.2:
                    body += '  # ' + r.choice(WORDS)
            if r.random() < 0.5:
                body = body[:-1] if not body.endswith(WORDS[0]) and body.endswith(',') else body
            return '[' + body + '\n]'
        sep = r.choice([', ', ',', ' , '])
        trailing = ',' if items and r.random() < 0.2 else ''
        pad = r.choice(['', ' '])
        return '[' + pad + sep.join(items) + trailing + pad + ']'

    def inline_table(self, depth, max_depth=3):
        r = self.r
        used = set()
        n = r.randint(0, 4)
        parts = []
        for _ in range(n):
            k = self.key(used)
            if depth < max_depth and r.random() < 0.3:
                v = self.inline_table(depth + 1, max_depth)
            elif r.random() < 0.15:
                v = self.array(depth + 1)
            else:
                v = self.scalar(datetimes=False)
                while v.startswith(('"""', "'''")):
                    v = self.scalar(datetimes=False)
            parts.append(f'{k}{r.choice([" = ", "=", "  =  "])}{v}')
        pad = r.choice(['', ' '])
        return '{' + pad + ', '.join(parts) + pad + '}'

    def value(self, depth=0):
        r = self.r
        p = r.random()
        if p < 0.12:
            return self.array(depth)
        if p < 0.2:
            return self.inline_table(depth)
        return self.scalar()

    def comment(self):
        return '# ' + ' '.join(self.r.choice(WORDS) for _ in range(self.r.randint(0, 8)))

    def kv_lines(self, n, used, comments=0.15, blank=0.1, dotted=0.05):
        r = self.r
        lines = []
        dotted_roots = {}
        for _ in range(n):
            if r.random() < comments:
                lines.append(r.choice(['', '  ']) + self.comment())
            if r.random() < blank:
                lines.append('')
            if r.random() < dotted:
                root = self.key(used)
                sub = set()
                for _ in range(r.randint(1, 3)):
                    lines.append(f'{root}.{self.key(sub)} = {self.scalar()}')
                continue
            line = f'{self.key(used)}{r.choice([" = ", "=", " =  ", "\t= "])}{self.value()}'
            if r.random() < comments:
                line += r.choice([' ', '  ', '\t']) + self.comment()
            lines.append(line)
        return lines

    # --------------------------------------------------------- documents
    def random_document(self):
        r = self.r
        top = set()
        lines = self.kv_lines(r.randint(0, 12), top)
        for _ in range(r.randint(0, 8)):
            lines.append('')
            name = self.key(top)
            p = r.random()
            if p < 0.25:
                for _ in range(r.randint(1, 4)):
                    lines.append(f'[[{name}]]')
                    lines += self.kv_lines(r.randint(0, 5), set())
            else:
                lines.append(r.choice(['', '  ']) + f'[{name}]' + (
                    '  ' + self.comment() if r.random() < 0.2 else ''))
                sub_used = set()
                lines += self.kv_lines(r.randint(0, 8), sub_used)
                for _ in range(r.randint(0, 3)):
                    lines.append('')
                    lines.append(f'[{name}.{self.key(sub_used)}]')
                    lines += self.kv_lines(r.randint(0, 5), set())
        if r.random() < 0.2:
            lines.append(self.comment())
        nl = '\r\n' if r.random() < 0.15 else '\n'
        text = nl.join(lines)
        if r.random() < 0.85:
            text += nl
        if r.random() < 0.1:
            text = nl * r.randint(1, 2) + text
        return text

    def pyproject(self):
        r = self.r
        name = f'pkg-{self.token(6)}'
        deps = ',\n'.join(f'    "{r.choice(WORDS)}-{self.token(4)}>={r.randint(0, 9)}.{r.randint(0, 20)}"'
                          for _ in range(r.randint(8, 16)))
        lines = [
            '[build-system]',
            'requires = ["setuptools>=61", "wheel"]',
            'build-backend = "setuptools.build_meta"',
            '',
            '[project]',
            f'name = "{name}"',
            f'version = "{r.randint(0, 5)}.{r.randint(0, 30)}.{r.randint(0, 9)}"',
            f'description = "{" ".join(r.choice(WORDS) for _ in range(10))}"',
            'readme = "README.md"',
            'requires-python = ">=3.9"',
            f'license = {{ text = "MIT" }}',
            f'authors = [{{ name = "{self.token(8)}", email = "{self.token(6)}@example.org" }}]',
            'classifiers = [',
            '    "Programming Language :: Python :: 3",',
            '    "License :: OSI Approved :: MIT License",',
            '    "Operating System :: OS Independent",',
            ']',
            f'dependencies = [\n{deps},\n]',
            '',
            '[project.optional-dependencies]',
        ]
        for g in ('dev', 'docs', 'test'):
            lines.append(f'{g} = [' + ', '.join(f'"{self.token(5)}>=1"' for _ in range(r.randint(2, 6))) + ']')
        lines += ['', '[project.scripts]', f'{name} = "{name.replace("-", "_")}.cli:main"', '',
                  '[project.urls]', f'Homepage = "https://example.org/{self.token(8)}"', '']
        for tool in ('ruff', 'mypy', 'pytest.ini_options', 'coverage.run', 'coverage.report',
                     'black', 'isort', 'tox'):
            lines.append(f'[tool.{tool}]')
            lines += self.kv_lines(r.randint(3, 9), {'lint', 'ini_options', 'run', 'report'},
                                   comments=0.2, blank=0.05, dotted=0.1)
            lines.append('')
        lines += ['[tool.ruff.lint]', 'select = ["E", "F", "W", "I", "UP", "B"]',
                  'ignore = ["E501"]', '', '[tool.ruff.lint.per-file-ignores]',
                  '"tests/*" = ["S101"]', '"__init__.py" = ["F401"]', '']
        return '\n'.join(lines)

    def large_config(self, sections=220):
        r = self.r
        top = set()
        lines = ['# generated configuration', f'title = "{self.token(10)}"', '']
        for _ in range(sections):
            name = self.key(top)
            lines.append(f'[{name}]')
            sub = set()
            lines += self.kv_lines(r.randint(4, 14), sub, comments=0.08, blank=0.03)
            for _ in range(r.randint(0, 2)):
                lines.append(f'[{name}.{self.key(sub)}]')
                lines += self.kv_lines(r.randint(2, 6), set(), comments=0.05)
            lines.append('')
        return '\n'.join(lines)

    def nested_inline(self, n=300):
        lines = []
        used = set()
        for _ in range(n):
            lines.append(f'{self.key(used)} = {self.inline_table(0, max_depth=6)}')
        return '\n'.join(lines) + '\n'

    def arrays_of_tables(self, n=400):
        r = self.r
        lines = []
        # tomlkit regroups interleaved arrays of tables, so each array's
        # tables are consecutive
        names = [self.bare_key() + self.token(3) for _ in range(4)]
        for i in range(n):
            name = names[i * len(names) // n]
            lines.append(f'[[{name}]]')
            lines += self.kv_lines(r.randint(2, 6), {'meta'}, comments=0.05, blank=0.0)
            if r.random() < 0.3:
                lines.append(f'[{name}.meta]')
                lines += self.kv_lines(r.randint(1, 3), set(), comments=0.0, blank=0.0)
            lines.append('')
        return '\n'.join(lines)

    def many_comments(self, sections=80):
        r = self.r
        lines = []
        top = set()
        for _ in range(sections):
            for _ in range(r.randint(1, 4)):
                lines.append(self.comment())
            lines.append(f'[{self.key(top)}]  ' + self.comment())
            lines += self.kv_lines(r.randint(3, 10), set(), comments=0.7, blank=0.2)
            lines.append('')
        return '\n'.join(lines)


def _valid(text):
    try:
        tomllib.loads(text)
        return True
    except tomllib.TOMLDecodeError:
        return False


def kind_document(kind, seed):
    for sub in range(1000):
        text = getattr(Gen((kind, seed, sub).__repr__()), kind)()
        if _valid(text):
            return text
    raise RuntimeError(f'no valid {kind} document for seed {seed}')


def random_document(seed):
    for sub in range(1000):
        text = Gen(('random', seed, sub).__repr__()).random_document()
        if _valid(text):
            return text
    raise RuntimeError(f'no valid document for seed {seed}')


if __name__ == '__main__':
    import sys
    for k in KINDS:
        t = kind_document(k, 0)
        print(k, len(t), t.count('\n'))
    bad = 0
    for s in range(int(sys.argv[1]) if len(sys.argv) > 1 else 200):
        random_document(s)
