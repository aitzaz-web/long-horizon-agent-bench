import json
from pathlib import Path

import pytest

import sqlparse
from sqlparse.lexer import tokenize

from corpus import SQLS, OPTION_SETS
from snaplib import parse_dump

SNAP = json.loads((Path(__file__).parent / 'snapshot.json').read_text(encoding='utf-8'))


def test_parse_trees():
    for s in SQLS:
        assert parse_dump(s) == SNAP['parse'][s], s


def test_split():
    for s in SQLS:
        exp = SNAP['split'][s]
        assert sqlparse.split(s) == exp[0], s
        assert sqlparse.split(s, strip_semicolon=True) == exp[1], s


def test_lexer():
    for s in SQLS:
        got = [[str(a), b] for a, b in tokenize(s)]
        assert got == SNAP['lex'][s], s


@pytest.mark.parametrize('idx', range(len(OPTION_SETS)))
def test_format(idx):
    opts = OPTION_SETS[idx]
    exp = SNAP['format'][idx]
    for s in SQLS:
        try:
            got = sqlparse.format(s, **opts)
        except Exception as e:
            got = 'ERR:' + type(e).__name__
        assert got == exp[s], (opts, s)
