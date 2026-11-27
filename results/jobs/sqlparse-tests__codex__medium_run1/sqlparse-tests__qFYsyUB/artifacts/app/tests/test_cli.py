import io
import sys
import pytest
from sqlparse import cli


def test_cli_stdout(tmp_path,capsys):
    path=tmp_path/'input.sql'
    path.write_text('select Foo, Bar from T where Foo=1;')
    assert cli.main(['-k','upper','-i','lower','-r','-s',str(path)])==0
    captured=capsys.readouterr()
    assert captured.out=='SELECT foo,\n       bar\nFROM t\nWHERE foo = 1;'
    assert captured.err==''
    assert path.read_text()=='select Foo, Bar from T where Foo=1;'


def test_cli_output_file_and_encoding(tmp_path,capsys):
    source=tmp_path/'in.sql'
    dest=tmp_path/'out.sql'
    source.write_bytes("select 'café';".encode('latin-1'))
    assert cli.main(['--encoding','latin-1','-k','upper','-o',str(dest),str(source)])==0
    assert dest.read_bytes()=="SELECT 'café';".encode('latin-1')
    assert capsys.readouterr().out==''


def test_cli_inplace_multiple(tmp_path,capsys):
    paths=[tmp_path/f'{i}.sql' for i in range(3)]
    for p in paths:
        p.write_text('select Foo;')
    assert cli.main(['--in-place','-k','upper','-i','lower',*[str(p) for p in paths]])==0
    assert all(p.read_text()=='SELECT foo;' for p in paths)
    assert capsys.readouterr().out==''


def test_cli_continues_after_read_error(tmp_path,capsys):
    p=tmp_path/'ok.sql'
    p.write_text('select 1')
    assert cli.main(['--in-place','-k','upper',str(tmp_path/'absent.sql'),str(p)])==1
    assert p.read_text()=='SELECT 1'
    assert 'Failed to read' in capsys.readouterr().err


@pytest.mark.parametrize('args,message', [
    (['a','b'],'Multiple files require'),
    (['-o','out','a','b'],'Cannot use -o/--outfile'),
    (['--in-place','-'],'Cannot use --in-place with stdin'),
])
def test_cli_incompatible(args,message,capsys):
    assert cli.main(args)==1
    capture=capsys.readouterr()
    assert message in capture.err
    assert capture.out==''


def test_cli_bad_format_preserves_files(tmp_path,capsys):
    p=tmp_path/'in.sql'
    p.write_text('select 1')
    out=tmp_path/'out.sql'
    out.write_text('valuable')
    for destination in [['--in-place'],['-o',str(out)]]:
        assert cli.main([*destination,'--indent_width','0',str(p)])==1
        assert p.read_text()=='select 1'
        assert out.read_text()=='valuable'
        assert 'Invalid options' in capsys.readouterr().err


def test_cli_write_failure(tmp_path,capsys):
    p=tmp_path/'in.sql'
    p.write_text('select 1')
    assert cli.main(['-o',str(tmp_path/'missing'/'out'),str(p)])==1
    assert 'Failed to open' in capsys.readouterr().err


def test_cli_stdin(monkeypatch,capsys):
    stream=io.TextIOWrapper(io.BytesIO(b'select Foo;'))
    monkeypatch.setattr(sys,'stdin',stream)
    assert cli.main(['-k','upper','-'])==0
    assert capsys.readouterr().out=='SELECT Foo;'
    assert not stream.buffer.closed


@pytest.mark.parametrize('args,code', [([],2),(['--help'],0),(['--keywords','wrong','-'],2),
                                      (['--unknown','-'],2)])
def test_cli_argparse(args,code,capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code==code
    captured=capsys.readouterr()
    assert 'sqlformat' in captured.out+captured.err


@pytest.mark.parametrize('arguments,options', [
    (['--strip-comments'],{'strip_comments':True}),
    (['-a'],{'reindent_aligned':True}),
    (['--reindent_aligned'],{'reindent_aligned':True}),
    (['-r','--indent_width','4'],{'reindent':True,'indent_width':4}),
    (['-r','--indent_after_first'],{'reindent':True,'indent_after_first':True}),
    (['--indent_columns'],{'indent_columns':True}),
    (['-r','--wrap_after','20'],{'reindent':True,'wrap_after':20}),
    (['-r','--comma_first','True'],{'reindent':True,'comma_first':True}),
    (['-r','--compact','True'],{'reindent':True,'compact':True}),
    (['--language','python','-r'],{'output_format':'python','reindent':True}),
    (['-l','php','-r'],{'output_format':'php','reindent':True}),
    (['--keywords','capitalize','--identifiers','upper'],
     {'keyword_case':'capitalize','identifier_case':'upper'}),
])
def test_cli_format_options(arguments,options,tmp_path,capsys):
    import sqlparse
    query='select aaa, bbb, case when x=1 then 2 else 3 end as val from foo /* c */ where x=2;'
    source=tmp_path/'query.sql'
    source.write_text(query)
    assert cli.main([*arguments,str(source)])==0
    capture=capsys.readouterr()
    assert capture.err==''
    assert capture.out==sqlparse.format(query,**options)


def test_cli_default_argv(tmp_path,monkeypatch,capsys):
    source=tmp_path/'query.sql'
    source.write_text('select 1;')
    monkeypatch.setattr(sys,'argv',['sqlformat','-k','upper',str(source)])
    assert cli.main()==0
    assert capsys.readouterr().out=='SELECT 1;'
