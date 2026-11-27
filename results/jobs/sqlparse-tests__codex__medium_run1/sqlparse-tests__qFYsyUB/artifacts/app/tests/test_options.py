import pytest
import sqlparse
from sqlparse.exceptions import SQLParseError


@pytest.mark.parametrize('option', ['strip_comments','strip_whitespace','use_space_around_operators',
    'indent_columns','reindent','reindent_aligned','indent_after_first','indent_tabs',
    'comma_first','compact'])
@pytest.mark.parametrize('value', ['yes',None,2,[],{}])
def test_invalid_booleans(option,value):
    with pytest.raises(SQLParseError):
        sqlparse.format('select x from t', **{option:value})


@pytest.mark.parametrize('option,values', [
    ('keyword_case',['UPPER','invalid','',1]),
    ('identifier_case',['LOWER','invalid','',1]),
    ('output_format',['SQL','json','',1]),
    ('truncate_strings',[0,1,-1,'oops',[],{}]),
    ('indent_width',[0,-1,'oops',None,[],{}]),
    ('wrap_after',[-1,'oops',None,[],{}]),
    ('right_margin',[0,9,-1,'oops',[],{}]),
])
def test_invalid_options(option,values):
    for value in values:
        with pytest.raises(SQLParseError):
            sqlparse.format('select 1', **{option:value})


@pytest.mark.parametrize('option,value', [('indent_width',1),('indent_width',4),('wrap_after',0),
                                         ('wrap_after',20),('truncate_strings',2)])
def test_integer_options_allow_strings(option,value):
    q="select aa,bb,cc,'abcdef' from tt where aa=1"
    assert sqlparse.format(q,reindent=True,**{option:str(value)}) == sqlparse.format(q,reindent=True,**{option:value})


def test_error_type():
    assert issubclass(SQLParseError,Exception)
    assert str(SQLParseError('broken SQL'))=='broken SQL'


@pytest.mark.parametrize('depth', [150,500])
def test_excessive_nesting_fails_cleanly(depth):
    with pytest.raises(SQLParseError):
        sqlparse.parse('select '+ '(' * depth + '1' + ')' * depth)


def test_grouping_depth_boundary():
    query='('*100+'1'+')'*100
    assert str(sqlparse.parse(query)[0]) == query
    with pytest.raises(SQLParseError):
        sqlparse.parse('('+query+')')


def test_grouping_token_limit():
    # SELECT and its following space plus 4,999 names and 4,998 commas
    # stay just below the documented 10,000 token limit.
    query='select '+','.join(['x']*4999)
    assert str(sqlparse.parse(query)[0])==query
    with pytest.raises(SQLParseError):
        sqlparse.parse(query+',x')
