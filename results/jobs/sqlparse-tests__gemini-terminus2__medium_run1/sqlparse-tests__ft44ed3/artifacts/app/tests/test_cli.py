import io
import os
import subprocess
import sys
import pytest

import sqlparse
from sqlparse import cli


class _FakeStdin:
    def __init__(self, raw_bytes):
        self.buffer = io.BytesIO(raw_bytes)


def test_cli_version_and_help(capsys):
    with pytest.raises(SystemExit) as exc_ver:
        cli.main(['--version'])
    assert exc_ver.value.code == 0
    out_ver = capsys.readouterr().out
    assert sqlparse.__version__ in out_ver

    with pytest.raises(SystemExit) as exc_help:
        cli.main(['--help'])
    assert exc_help.value.code == 0
    out_help = capsys.readouterr().out
    assert 'sqlformat' in out_help
    assert '--in-place' in out_help


def test_cli_file_to_stdout_and_all_formatting_flags(tmp_path, capsys):
    sql_file = tmp_path / 'query.sql'
    sql_file.write_text(
        '/* c */ select MyCol, SecondCol from tbl where a=1',
        encoding='utf-8',
    )

    rc = cli.main([
        '-k', 'upper',
        '-i', 'lower',
        '--strip-comments',
        '-r',
        '--indent_width', '4',
        '--indent_after_first',
        '--indent_columns',
        '-s',
        '--wrap_after', '10',
        '--comma_first', '1',
        '--compact', '',
        str(sql_file),
    ])
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ''
    assert 'SELECT' in captured.out
    assert 'mycol' in captured.out
    assert '/* c */' not in captured.out
    assert 'a = 1' in captured.out


def test_cli_aligned_and_language_options(tmp_path, capsys):
    sql_file = tmp_path / 'q.sql'
    sql_file.write_text('SELECT a, b FROM t WHERE x = 1', encoding='utf-8')

    rc_py = cli.main(['-a', '-l', 'python', str(sql_file)])
    assert rc_py == 0
    out_py = capsys.readouterr().out
    assert out_py.startswith("sql = ('SELECT a,")

    rc_php = cli.main(['-l', 'php', str(sql_file)])
    assert rc_php == 0
    out_php = capsys.readouterr().out
    assert out_php.startswith('$sql = "SELECT a, b FROM t WHERE x = 1";')


def test_cli_stdin_and_custom_encoding(monkeypatch, tmp_path, capsys):
    raw = "select 'café'".encode('latin-1')
    fake_stdin = _FakeStdin(raw)
    monkeypatch.setattr(sys, 'stdin', fake_stdin)

    out_file = tmp_path / 'out.sql'
    rc = cli.main(['--encoding', 'latin-1', '-k', 'upper', '-o', str(out_file), '-'])
    assert rc == 0
    assert capsys.readouterr().err == ''
    assert out_file.read_bytes().decode('latin-1') == "SELECT 'café'"
    # Underlying buffer must still be open (detached, not closed!)
    assert not fake_stdin.buffer.closed


def test_cli_in_place_single_and_multiple_files(tmp_path, capsys):
    f1 = tmp_path / 'one.sql'
    f2 = tmp_path / 'two.sql'
    f1.write_text('select 1;', encoding='utf-8')
    f2.write_text('select 2;', encoding='utf-8')

    rc = cli.main(['--in-place', '-k', 'upper', str(f1), str(f2)])
    assert rc == 0
    assert capsys.readouterr().out == ''
    assert f1.read_text(encoding='utf-8') == 'SELECT 1;'
    assert f2.read_text(encoding='utf-8') == 'SELECT 2;'


def test_cli_error_conditions_and_non_clobbering(tmp_path, capsys, grouping_limits):
    f_ok = tmp_path / 'ok.sql'
    f_ok.write_text('select 1;', encoding='utf-8')
    f_missing = tmp_path / 'does_not_exist.sql'

    # 1. Missing single file -> exit 1
    assert cli.main([str(f_missing)]) == 1
    assert '[ERROR]' in capsys.readouterr().err

    # 2. --in-place with stdin '-' -> exit 1
    assert cli.main(['--in-place', '-']) == 1
    assert 'Cannot use --in-place with stdin' in capsys.readouterr().err

    # 3. Multiple files without --in-place -> exit 1
    f_other = tmp_path / 'other.sql'
    f_other.write_text('select 2;', encoding='utf-8')
    assert cli.main([str(f_ok), str(f_other)]) == 1
    assert 'Multiple files require --in-place' in capsys.readouterr().err

    # 4. Multiple files with -o/--outfile -> exit 1
    assert cli.main(['--in-place', '-o', str(tmp_path / 'x.sql'), str(f_ok), str(f_other)]) == 1
    assert 'Cannot use -o/--outfile with multiple files' in capsys.readouterr().err

    # 5. Multiple files with --in-place where first fails: second is STILL processed, exit code is 1!
    assert cli.main(['--in-place', '-k', 'upper', str(f_missing), str(f_other)]) == 1
    assert '[ERROR]' in capsys.readouterr().err
    assert f_other.read_text(encoding='utf-8') == 'SELECT 2;'

    # 6. Invalid formatter option value (indent_width=0) -> exit 1 and file untouched
    assert cli.main(['--in-place', '--indent_width', '0', str(f_ok)]) == 1
    assert 'Invalid options' in capsys.readouterr().err
    assert f_ok.read_text(encoding='utf-8') == 'select 1;'

    # 7. Unwritable outfile (directory path) -> exit 1
    assert cli.main(['-o', str(tmp_path), str(f_ok)]) == 1
    assert 'Failed to open' in capsys.readouterr().err

    # 8. Formatting failure (grouping limit exceeded) with --in-place and --outfile
    # must NOT empty or overwrite target files!
    grouping_limits.MAX_GROUPING_DEPTH = 2
    deep_sql = 'SELECT ' + '(' * 6 + '1' + ')' * 6
    f_deep = tmp_path / 'deep.sql'
    f_deep.write_text(deep_sql, encoding='utf-8')

    existing_out = tmp_path / 'existing_out.sql'
    existing_out.write_text('KEEP ME', encoding='utf-8')

    assert cli.main(['--in-place', '-r', str(f_deep)]) == 1
    assert 'Failed to format' in capsys.readouterr().err
    assert f_deep.read_text(encoding='utf-8') == deep_sql

    assert cli.main(['-r', '-o', str(existing_out), str(f_deep)]) == 1
    assert 'Failed to format' in capsys.readouterr().err
    assert existing_out.read_text(encoding='utf-8') == 'KEEP ME'


def test_python_dash_m_sqlparse_entrypoint(tmp_path):
    sql_file = tmp_path / 'entry.sql'
    sql_file.write_text('select id from users;', encoding='utf-8')
    env = os.environ.copy()
    py_paths = [p for p in sys.path if p]
    if py_paths:
        existing = env.get('PYTHONPATH', '')
        env['PYTHONPATH'] = os.pathsep.join(py_paths + ([existing] if existing else []))

    proc = subprocess.run(
        [sys.executable, '-m', 'sqlparse', '-k', 'upper', str(sql_file)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout == 'SELECT id FROM users;'
