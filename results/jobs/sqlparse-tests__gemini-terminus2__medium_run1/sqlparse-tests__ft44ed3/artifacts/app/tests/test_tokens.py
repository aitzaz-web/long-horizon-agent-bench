import pytest

import sqlparse
from sqlparse import tokens as T
from sqlparse.exceptions import SQLParseError


def test_package_metadata_and_exceptions():
    assert isinstance(sqlparse.__version__, str)
    assert len(sqlparse.__version__.split('.')) >= 2
    assert issubclass(SQLParseError, Exception)
    err = SQLParseError('bad sql')
    assert str(err) == 'bad sql'


def test_root_token_properties():
    assert T.Token == ()
    assert T.Token.parent is None
    assert repr(T.Token) == 'Token'
    assert T.Token in T.Token
    assert None not in T.Token


def test_token_hierarchy_and_repr():
    assert T.Text == ('Text',)
    assert T.Text.parent is T.Token
    assert repr(T.Text) == 'Token.Text'

    assert T.Whitespace == ('Text', 'Whitespace')
    assert T.Whitespace.parent is T.Text
    assert repr(T.Whitespace) == 'Token.Text.Whitespace'

    assert T.Newline == ('Text', 'Whitespace', 'Newline')
    assert T.Newline.parent is T.Whitespace
    assert repr(T.Newline) == 'Token.Text.Whitespace.Newline'

    assert T.Keyword.DML is T.DML
    assert T.Keyword.DDL is T.DDL
    assert T.Keyword.CTE is T.CTE
    assert T.DML.parent is T.Keyword
    assert T.DDL.parent is T.Keyword
    assert T.CTE.parent is T.Keyword
    assert repr(T.DML) == 'Token.Keyword.DML'

    assert T.String is T.Literal.String
    assert T.Number is T.Literal.Number
    assert T.Comparison is T.Operator.Comparison
    assert T.Command is T.Generic.Command

    # Aliases on root Token
    assert T.Token.Token is T.Token
    assert T.Token.String is T.String
    assert T.Token.Number is T.Number


def test_token_contains_semantics():
    assert T.DML in T.Keyword
    assert T.DML in T.Token
    assert T.DML in T.DML
    assert T.Keyword not in T.DML
    assert T.DDL not in T.DML
    assert T.Newline in T.Whitespace
    assert T.Newline in T.Text
    assert T.Whitespace not in T.Newline
    assert T.String.Single in T.String
    assert T.String.Single in T.Literal
    assert T.String.Single not in T.Number
    assert None not in T.Keyword
    assert None not in T.DML
    # Sibling whose name starts with same characters is NOT contained
    sub1 = T.Keyword.Foo
    sub2 = T.Keyword.FooBar
    assert sub2 not in sub1
    assert sub1 not in sub2


def test_dynamic_subtoken_creation_and_caching():
    custom = T.Keyword.CustomTestSubType
    assert custom == ('Keyword', 'CustomTestSubType')
    assert custom.parent is T.Keyword
    assert T.Keyword.CustomTestSubType is custom
    assert custom in T.Keyword
    assert repr(custom) == 'Token.Keyword.CustomTestSubType'

    with pytest.raises(AttributeError):
        _ = T.Token.__nonexistent_dunder__


@pytest.mark.parametrize(
    'attr',
    [
        'Token', 'Text', 'Whitespace', 'Newline', 'Error', 'Other',
        'Keyword', 'Name', 'Literal', 'String', 'Number', 'Punctuation',
        'Operator', 'Comparison', 'Wildcard', 'Comment', 'Assignment',
        'Generic', 'Command', 'DML', 'DDL', 'CTE',
    ],
)
def test_all_documented_token_types_present(attr):
    tok_type = getattr(T, attr)
    assert tok_type in T.Token
    assert repr(tok_type).startswith('Token')
