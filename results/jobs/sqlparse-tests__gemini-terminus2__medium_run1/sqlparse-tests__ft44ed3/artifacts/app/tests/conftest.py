import pytest

import sqlparse.engine.grouping
from sqlparse.lexer import Lexer


@pytest.fixture
def default_lexer():
    lex = Lexer.get_default_instance()
    try:
        yield lex
    finally:
        lex.default_initialization()


@pytest.fixture
def grouping_limits():
    orig_depth = sqlparse.engine.grouping.MAX_GROUPING_DEPTH
    orig_tokens = sqlparse.engine.grouping.MAX_GROUPING_TOKENS
    try:
        yield sqlparse.engine.grouping
    finally:
        sqlparse.engine.grouping.MAX_GROUPING_DEPTH = orig_depth
        sqlparse.engine.grouping.MAX_GROUPING_TOKENS = orig_tokens
