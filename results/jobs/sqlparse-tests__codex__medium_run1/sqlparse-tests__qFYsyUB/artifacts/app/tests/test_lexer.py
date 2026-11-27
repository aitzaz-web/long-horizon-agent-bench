import io
import json
from pathlib import Path
import pytest
import sqlparse
from sqlparse import tokens as T
from sqlparse.lexer import Lexer


def test_lexer_configuration():
    lex=Lexer.get_default_instance()
    assert Lexer.get_default_instance() is lex
    try:
        lex.clear()
        lex.set_SQL_REGEX([(r'\s+',T.Whitespace),(r'[a-z]+',T.Name)])
        assert list(lex.get_tokens('AbC 123')) == [(T.Name,'AbC'),(T.Whitespace,' '),
            (T.Error,'1'),(T.Error,'2'),(T.Error,'3')]
        lex.add_keywords({'CUSTOMWORD':T.Keyword})
        assert lex.is_keyword('customword')==(T.Keyword,'customword')
        assert lex.is_keyword('unknown')==(T.Name,'unknown')
        lex.add_keywords({'CUSTOMWORD':T.Name.Builtin,'SECONDWORD':T.Keyword.DDL})
        assert lex.is_keyword('Customword')==(T.Keyword,'Customword')
        assert lex.is_keyword('secondword')==(T.Keyword.DDL,'secondword')
        lex.clear()
        assert lex.is_keyword('customword')==(T.Name,'customword')
        assert list(lex.get_tokens('xy')) == [(T.Error,'x'),(T.Error,'y')]
        lex.default_initialization()
        lex.add_keywords({'CUSTOMWORD':T.Keyword})
        assert list(lex.get_tokens('customword')) == [(T.Keyword,'customword')]
        assert sqlparse.parse('customword')[0][0].ttype is T.Keyword
        lex.set_SQL_REGEX([(r'ZORDER\s+BY\b',T.Keyword),(r'\s+',T.Whitespace),(r'\w+',T.Name)])
        assert list(lex.get_tokens('zorder By x')) == [(T.Keyword,'zorder By'),(T.Whitespace,' '),(T.Name,'x')]
    finally:
        lex.default_initialization()
    assert lex.is_keyword('customword') == (T.Name,'customword')


@pytest.mark.parametrize('value',[None,42,[],{},iter(['select'])])
def test_invalid_input(value):
    with pytest.raises(TypeError):
        list(Lexer.get_default_instance().get_tokens(value))
    with pytest.raises(TypeError):
        sqlparse.parse(value)


def test_stream_lexing():
    lex=Lexer.get_default_instance()
    expected=[(T.Keyword.DML,'select'),(T.Whitespace,' '),(T.Literal.Number.Integer,'1')]
    assert list(lex.get_tokens(io.StringIO('select 1'))) == expected
    assert list(lex.get_tokens(b'select 1')) == expected
    assert list(lex.get_tokens('select 1'.encode('utf-16'),'utf-16')) == expected


LEXICAL=json.loads((Path(__file__).parent/'lexical_cases.json').read_text())
@pytest.mark.parametrize('chunk',[LEXICAL[i:i+50] for i in range(0,len(LEXICAL),50)])
def test_dialect_tokens(chunk):
    lex=Lexer.get_default_instance()
    for query,expected in chunk:
        assert [[str(t),v] for t,v in lex.get_tokens(query)] == expected, query
