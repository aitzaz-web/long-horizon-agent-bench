"""Milestone 5: sqlformat --lint command line mode."""

import subprocess
import sys

STAR = 'SP001 Avoid SELECT *; list the columns explicitly'
DEL = 'SP002 DELETE without WHERE clause affects every row'


def run(args, cwd, stdin=None):
    return subprocess.run(
        [sys.executable, '-m', 'sqlparse', *args],
        cwd=cwd, input=stdin, capture_output=True, text=True, timeout=60)


def test_single_file_with_findings(tmp_path):
    r"""Spec: Extend the existing CLI (`sqlformat`, also run as `python -m sqlparse`):
    Spec: `--lint` switches to lint mode.
    Spec: print each diagnostic to stdout as `{name}:{line}:{column}: {code} {message}`, one per line
    Spec: Otherwise `1` if at least one diagnostic was printed, otherwise `0`.
    """
    (tmp_path / 'a.sql').write_text('SELECT * FROM t\n')
    r = run(['--lint', 'a.sql'], tmp_path)
    assert r.returncode == 1
    assert r.stdout == f'a.sql:1:8: {STAR}\n'


def test_clean_file_exits_zero(tmp_path):
    r"""Spec: Otherwise `1` if at least one diagnostic was printed, otherwise `0`.
    Spec: Nothing else is written to stdout.
    """
    (tmp_path / 'ok.sql').write_text('SELECT a FROM t WHERE b = 1;\n')
    r = run(['--lint', 'ok.sql'], tmp_path)
    assert r.returncode == 0
    assert r.stdout == ''


def test_multiple_files_without_in_place(tmp_path):
    r"""Spec: Several files do **not** need `--in-place`.
    Spec: For each file, in the order given,
    Spec: in the order `lint()` returns them.
    """
    (tmp_path / 'b.sql').write_text('DELETE FROM t\n')
    (tmp_path / 'a.sql').write_text('SELECT a FROM t;\nSELECT * FROM u\n')
    r = run(['--lint', 'b.sql', 'a.sql'], tmp_path)
    assert r.returncode == 1
    assert r.stdout == f'b.sql:1:1: {DEL}\na.sql:2:8: {STAR}\n'


def test_name_is_printed_as_given(tmp_path):
    r"""Spec: `{name}` is the file name exactly as given on the command line
    """
    (tmp_path / 'sub').mkdir()
    (tmp_path / 'sub' / 'q.sql').write_text('SELECT * FROM t')
    r = run(['--lint', 'sub/q.sql'], tmp_path)
    assert r.stdout == f'sub/q.sql:1:8: {STAR}\n'


def test_stdin(tmp_path):
    r"""Spec: `-` means read from standard input.
    Spec: or `<stdin>` for `-`.
    """
    r = run(['--lint', '-'], tmp_path, stdin='DELETE FROM t')
    assert r.returncode == 1
    assert r.stdout == f'<stdin>:1:1: {DEL}\n'


def test_select_and_ignore(tmp_path):
    r"""Spec: `--select CODES` and `--ignore CODES` take a comma-separated list of codes
    Spec: behave like the `lint()` parameters.
    """
    (tmp_path / 'a.sql').write_text('select * from a, b')
    r = run(['--lint', '--select', 'SP004', 'a.sql'], tmp_path)
    assert r.stdout == 'a.sql:1:16: SP004 Implicit comma join; use an explicit JOIN\n'
    r = run(['--lint', '--ignore', 'SP001,SP004', 'a.sql'], tmp_path)
    assert r.returncode == 0
    assert r.stdout == ''
    r = run(['--lint', '--select', 'SP001,SP004', '--ignore', 'SP004',
             'a.sql'], tmp_path)
    assert r.stdout == f'a.sql:1:8: {STAR}\n'


def test_unknown_code_is_an_error(tmp_path):
    r"""Spec: An unknown code in `--select` or `--ignore` writes an error line starting with `[ERROR]` to stderr and exits without linting anything.
    Spec: Exit status: `2` if any error occurred
    """
    (tmp_path / 'a.sql').write_text('SELECT * FROM t')
    r = run(['--lint', '--select', 'SP999', 'a.sql'], tmp_path)
    assert r.returncode == 2
    assert r.stdout == ''
    assert r.stderr.startswith('[ERROR]')


def test_unreadable_file_continues_and_exits_two(tmp_path):
    r"""Spec: If a file cannot be read, write an error line starting with `[ERROR]` to stderr and carry on with the remaining files.
    Spec: Exit status: `2` if any error occurred
    """
    (tmp_path / 'a.sql').write_text('SELECT * FROM t')
    r = run(['--lint', 'missing.sql', 'a.sql'], tmp_path)
    assert r.returncode == 2
    assert r.stdout == f'a.sql:1:8: {STAR}\n'
    assert '[ERROR]' in r.stderr


def test_unreadable_file_alone_exits_two(tmp_path):
    r"""Spec: If a file cannot be read, write an error line starting with `[ERROR]` to stderr
    Spec: Exit status: `2` if any error occurred
    """
    r = run(['--lint', 'missing.sql'], tmp_path)
    assert r.returncode == 2
    assert r.stdout == ''
    assert r.stderr.startswith('[ERROR]')


def test_lint_with_in_place_is_rejected(tmp_path):
    r"""Spec: `--lint` combined with `--in-place` or `-o/--outfile` writes an error line starting with `[ERROR]` to stderr and exits without linting anything.
    """
    f = tmp_path / 'a.sql'
    f.write_text('select * from t')
    r = run(['--lint', '--in-place', 'a.sql'], tmp_path)
    assert r.returncode == 2
    assert r.stderr.startswith('[ERROR]')
    assert r.stdout == ''
    assert f.read_text() == 'select * from t'


def test_lint_with_outfile_is_rejected(tmp_path):
    r"""Spec: `--lint` combined with `--in-place` or `-o/--outfile` writes an error line starting with `[ERROR]` to stderr and exits without linting anything.
    """
    (tmp_path / 'a.sql').write_text('select * from t')
    r = run(['--lint', '-o', 'out.sql', 'a.sql'], tmp_path)
    assert r.returncode == 2
    assert r.stderr.startswith('[ERROR]')
    assert not (tmp_path / 'out.sql').exists()


def test_formatting_options_ignored_in_lint_mode(tmp_path):
    r"""Spec: In lint mode no formatting is done, and formatting options are accepted but ignored.
    """
    (tmp_path / 'a.sql').write_text('SELECT * FROM t\n')
    r = run(['--lint', '-r', '-k', 'lower', 'a.sql'], tmp_path)
    assert r.returncode == 1
    assert r.stdout == f'a.sql:1:8: {STAR}\n'


def test_encoding_option(tmp_path):
    r"""Spec: Files are read using the `--encoding` option (default utf-8).
    """
    (tmp_path / 'l.sql').write_bytes("SELECT 'é', * FROM t".encode('latin-1'))
    r = run(['--lint', '--encoding', 'latin-1', 'l.sql'], tmp_path)
    assert r.returncode == 1
    assert r.stdout == f'l.sql:1:13: {STAR}\n'


def test_formatting_still_works_without_lint(tmp_path):
    r"""Spec: Without `--lint`, the CLI must behave exactly as before.
    """
    (tmp_path / 'a.sql').write_text('select * from t')
    r = run(['-k', 'upper', 'a.sql'], tmp_path)
    assert r.returncode == 0
    assert r.stdout == 'SELECT * FROM t'
