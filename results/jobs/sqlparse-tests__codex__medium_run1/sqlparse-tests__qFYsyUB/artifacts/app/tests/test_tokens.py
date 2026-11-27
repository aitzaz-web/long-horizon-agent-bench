import pytest
from sqlparse import sql, tokens as T


@pytest.mark.parametrize('ttype,value,flags,normalized', [
    (T.Keyword, 'sElEcT', (False,True,False,False), 'SELECT'),
    (T.Keyword.DML, 'select', (False,True,False,False), 'SELECT'),
    (T.Name, 'MiXeD', (False,False,False,False), 'MiXeD'),
    (T.Newline, '\n', (False,False,True,True), '\n'),
    (T.Whitespace, ' ', (False,False,True,False), ' '),
    (T.Literal.Number.Integer, 42, (False,False,False,False), '42'),
    (None, 'x', (False,False,False,False), 'x'),
])
def test_token(ttype, value, flags, normalized):
    token = sql.Token(ttype, value)
    assert str(token) == str(value)
    assert token.value == str(value)
    assert token.ttype is ttype
    assert token.parent is None
    assert (token.is_group, token.is_keyword, token.is_whitespace, token.is_newline) == flags
    assert token.normalized == normalized
    assert not token.within(sql.TokenList)
    assert not token.has_ancestor(sql.TokenList())


@pytest.mark.parametrize('ttype,value,wanted,regex,expected', [
    (T.Keyword, 'select', 'SeLeCt', False, True),
    (T.Keyword, 'select', ['FROM','select'], False, True),
    (T.Keyword, 'select', [], False, False),
    (T.Keyword, 'select', None, False, True),
    (T.Keyword, 'select', '^s.l', True, True),
    (T.Keyword, 'select', ['FROM','LeC'], True, True),
    (T.Keyword, 'select', '^from$', True, False),
    (T.Name, 'Foo', 'foo', False, False),
    (T.Name, 'Foo', 'Foo', False, True),
    (T.Name, 'Foo', 'foo', True, False),
    (T.Name, 'Foo', '^F.o$', True, True),
    (T.Name, 'Foo', ['bar','oo'], True, True),
])
def test_match(ttype, value, wanted, regex, expected):
    token = sql.Token(ttype,value)
    assert token.match(ttype,wanted,regex=regex) is expected
    assert token.match(T.Error,wanted,regex=regex) is False


def test_token_type_hierarchy():
    assert T.String is T.Literal.String
    assert T.Number is T.Literal.Number
    assert T.DML is T.Keyword.DML
    assert T.DDL is T.Keyword.DDL
    assert T.CTE is T.Keyword.CTE
    assert T.Comparison is T.Operator.Comparison
    for parent, child in [(T.Token,T.Name), (T.Keyword,T.DML), (T.Literal,T.String.Single),
                          (T.Number,T.Number.Integer), (T.Whitespace,T.Newline)]:
        assert child in parent
        assert parent in parent
        assert parent not in child
        assert None not in parent
    assert T.Name not in T.Keyword
    assert T.Keyword.DML.parent is T.Keyword
    assert repr(T.Token) == 'Token'
    assert repr(T.String.Single) == 'Token.Literal.String.Single'


def make_list():
    return sql.TokenList([sql.Token(T.Whitespace,' '), sql.Token(T.Comment.Single,'--c\n'),
                          sql.Token(T.Name,'a'),sql.Token(T.Whitespace,' '),
                          sql.Token(T.Punctuation,','),sql.Token(T.Name,'b')])


def test_navigation():
    g = make_list()
    assert g.token_first() is g[1]
    assert g.token_first(skip_ws=False) is g[0]
    assert g.token_first(skip_cm=True) is g[2]
    assert g.token_first(skip_ws=False,skip_cm=True) is g[0]
    assert g.token_next(-1) == (1,g[1])
    assert g.token_next(-1,skip_cm=True) == (2,g[2])
    assert g.token_next(2) == (4,g[4])
    assert g.token_next(2,skip_ws=False) == (3,g[3])
    assert g.token_next(5) == (None,None)
    assert g.token_next(None) == (None,None)
    assert g.token_prev(4) == (2,g[2])
    assert g.token_prev(4,skip_ws=False) == (3,g[3])
    assert g.token_prev(2,skip_cm=True) == (None,None)
    assert g.token_prev(0) == (None,None)
    assert g.token_next_by(t=T.Name) == (2,g[2])
    assert g.token_next_by(t=T.Name,idx=2) == (5,g[5])
    assert g.token_next_by(t=T.Name,end=2) == (None,None)
    assert g.token_next_by(t=T.Comment) == (1,g[1])
    assert g.token_next_by(m=(T.Punctuation,',')) == (4,g[4])
    assert g.token_next_by(m=(T.Name,'z')) == (None,None)
    assert g.token_index(g[5],g[2]) == 5
    with pytest.raises(ValueError):
        g.token_index(g[2],3)
    assert g.token_matching(lambda t:t.ttype is T.Name,0) is g[2]
    assert g.token_matching([lambda t:t.value=='b',lambda t:t.value==','],0) is g[4]
    assert g.token_not_matching(lambda t:t.is_whitespace,0) == (1,g[1])
    assert sql.TokenList().token_first() is None
    assert g.get_name() is g.get_alias() is g.get_real_name() is None
    assert not g.has_alias()


@pytest.mark.parametrize('include_end',[False,True])
def test_grouping_and_extend(include_end):
    g=sql.TokenList([sql.Token(T.Name,c) for c in 'abcd'])
    original=list(g)
    grouped=g.group_tokens(sql.Identifier,1,2,include_end=include_end)
    assert grouped.tokens == original[1:3 if include_end else 2]
    assert grouped.parent is g
    assert all(t.parent is grouped for t in grouped)
    assert str(g)=='abcd'
    g.group_tokens(sql.Identifier,1,len(g.tokens)-1,extend=True)
    assert g[1] is grouped
    assert str(grouped)=='bcd'
    assert [t.value for t in g.flatten()]==list('abcd')
    assert all(t.parent is grouped for t in original[1:])


@pytest.mark.parametrize('by_index',[False,True])
@pytest.mark.parametrize('skip_ws',[False,True])
def test_insertion(by_index,skip_ws):
    a,ws,b=[sql.Token(t,v) for t,v in [(T.Name,'a'),(T.Whitespace,' '),(T.Name,'b')]]
    g=sql.TokenList([a,ws,b])
    x=sql.Token(T.Name,'x')
    g.insert_after(0 if by_index else a,x,skip_ws=skip_ws)
    assert str(g)==('a xb' if skip_ws else 'ax b')
    assert x.parent is g
    y=sql.Token(T.Name,'y')
    g.insert_before(g.token_index(b) if by_index else b,y)
    assert g.tokens[-2:] == [y,b]
    assert y.parent is g
    z=sql.Token(T.Name,'z')
    g.insert_after(b,z)
    assert g.tokens[-1] is z and z.parent is g


def test_nested_ancestry():
    leaf=sql.Token(T.Name,'a')
    inner=sql.Identifier([leaf])
    outer=sql.Function([inner])
    root=sql.Statement([outer])
    assert leaf.within(sql.Function)
    assert leaf.within(sql.Identifier)
    assert leaf.has_ancestor(root)
    assert not leaf.is_child_of(root)
    assert leaf.is_child_of(inner)
    assert not root.within(sql.Statement)


@pytest.mark.parametrize('skip_ws',[False,True])
@pytest.mark.parametrize('skip_cm',[False,True])
def test_navigation_all_positions(skip_ws,skip_cm):
    g=sql.TokenList([sql.Token(T.Whitespace,' '),sql.Comment([sql.Token(T.Comment.Multiline,'/*c*/')]),
                    sql.Token(T.Name,'a'),sql.Token(T.Newline,'\n'),
                    sql.Token(T.Comment.Single,'-- c\n'),sql.Identifier([sql.Token(T.Name,'b')]),
                    sql.Token(T.Whitespace,' ')])
    eligible=[i for i,t in enumerate(g) if not (
        (skip_ws and t.is_whitespace) or
        (skip_cm and (isinstance(t,sql.Comment) or t.ttype in T.Comment)))]
    assert g.token_first(skip_ws,skip_cm) is g[eligible[0]]
    for idx in range(-1,len(g.tokens)+1):
        following=[i for i in eligible if i>idx]
        previous=[i for i in eligible if i<idx]
        assert g.token_next(idx,skip_ws,skip_cm)==((following[0],g[following[0]]) if following else (None,None))
        assert g.token_prev(idx,skip_ws,skip_cm)==((previous[-1],g[previous[-1]]) if previous else (None,None))
    assert g.token_next_by(i=sql.Identifier)==(5,g[5])
    assert g.token_next_by(i=(sql.Comment,sql.Identifier))==(1,g[1])
    assert g.token_next_by(i=sql.Identifier,end=5)==(None,None)
    assert g.token_next_by(t=(T.Name,T.Comment))==(2,g[2])
    assert g.token_next_by(m=(T.Name,'^a$',True))==(2,g[2])
    assert g.token_next_by(i=sql.Identifier,t=T.Comment)==(4,g[4])


def test_insert_after_trailing_space():
    a=sql.Token(T.Name,'a'); ws=sql.Token(T.Whitespace,' ')
    g=sql.TokenList([a,ws])
    b=sql.Token(T.Name,'b')
    g.insert_after(a,b)
    assert g.tokens==[a,ws,b]
    assert b.parent is g


def test_empty_statement_and_identifier():
    assert sql.Statement().get_type()=='UNKNOWN'
    assert sql.Statement([sql.Token(T.Whitespace,' ')]).get_type()=='UNKNOWN'
    i=sql.Identifier()
    assert i.get_name() is i.get_real_name() is i.get_alias() is None
    assert i.get_parent_name() is i.get_typecast() is i.get_ordering() is None
    assert list(i.get_array_indices())==[]
    assert not i.is_wildcard()
    assert not i.has_alias()
