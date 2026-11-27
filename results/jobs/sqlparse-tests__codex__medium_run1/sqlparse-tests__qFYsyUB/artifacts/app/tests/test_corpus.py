import io
import json
from pathlib import Path

import pytest
import sqlparse
from sqlparse import sql
from behavior import describe

DATA = Path(__file__).parent
PARSE = json.loads((DATA / 'parse_cases.json').read_text())
FORMATS = json.loads((DATA / 'format_cases.json').read_text())
# Keep related options together to make a failure easy to reproduce.
FORMAT_GROUPS = {}
for query, options, expected in FORMATS:
    FORMAT_GROUPS.setdefault(query, []).append((options, expected))


@pytest.mark.parametrize('case', PARSE, ids=lambda c: repr(c['sql'])[:100])
def test_parse_and_split(case):
    query = case['sql']
    statements = sqlparse.parse(query)
    assert isinstance(statements, tuple)
    assert [describe(s) for s in statements] == case['tree']
    assert [describe(s) for s in sqlparse.parsestream(io.StringIO(query))] == case['tree']
    assert sqlparse.split(query) == case['split']
    assert sqlparse.split(query, strip_semicolon=True) == case['stripped']
    for statement in statements:
        leaves = list(statement.flatten())
        assert ''.join(t.value for t in leaves) == str(statement)
        offset = 0
        for leaf in leaves:
            assert not leaf.is_group
            assert list(leaf.flatten()) == [leaf]
            assert leaf.has_ancestor(statement)
            assert leaf.within(sql.Statement)
            assert leaf.is_child_of(leaf.parent)
            assert not leaf.has_ancestor(leaf)
            for pos in range(offset, offset + len(leaf.value)):
                assert statement.get_token_at_offset(pos) is leaf
            offset += len(leaf.value)
        assert statement.get_token_at_offset(-1) is None
        assert statement.get_token_at_offset(offset) is None
        def parents(group):
            assert list(group) == group.tokens
            assert list(group.get_sublists()) == [t for t in group if t.is_group]
            for i, child in enumerate(group.tokens):
                assert child.parent is group
                assert group[i] is child
                assert group.token_index(child) == i
                if child.is_group:
                    parents(child)
        parents(statement)


@pytest.mark.parametrize('query', list(FORMAT_GROUPS), ids=lambda q: repr(q)[:100])
def test_format_corpus(query):
    for options, expected in FORMAT_GROUPS[query]:
        assert sqlparse.format(query, **options) == expected, options


@pytest.mark.parametrize('encoding', ['utf-8', 'latin-1', 'utf-16', 'utf-32'])
def test_encoded_input(encoding):
    query = "select 'café', résumé from t; select 2;"
    raw = query.encode(encoding)
    assert [str(s) for s in sqlparse.parse(raw, encoding)] == [str(s) for s in sqlparse.parse(query)]
    assert sqlparse.split(raw, encoding) == sqlparse.split(query)
    assert sqlparse.format(raw, encoding, keyword_case='upper') == sqlparse.format(query, keyword_case='upper')


def test_default_encodings_and_empty_stream():
    for raw in ["select 'café'".encode(), b"select 'caf\xe9'"]:
        assert str(sqlparse.parse(raw)[0]) == "select 'café'"
    assert list(sqlparse.parsestream(io.StringIO(''))) == []
    assert sqlparse.parse('') == ()
    assert sqlparse.split('') == []
    assert sqlparse.format('') == ''
