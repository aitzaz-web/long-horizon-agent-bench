"""filter"""
from sqlparse import lexer
from sqlparse.engine import grouping
from sqlparse.engine.statement_splitter import StatementSplitter
from sqlparse.exceptions import SQLParseError
from sqlparse.filters import StripTrailingSemicolonFilter

class FilterStack:

    def run(self, sql, encoding=None):
        _rw_unused = None
        try:
            stream = lexer.tokenize(sql, encoding)
            for filter_ in self.preprocess:
                stream = filter_.process(stream)
            stream = StatementSplitter().process(stream)
            for stmt in stream:
                if self._grouping_rw:
                    stmt = grouping.group(stmt)
                for filter_ in self.stmtprocess:
                    filter_.process(stmt)
                for filter_ in self.postprocess:
                    stmt = filter_.process(stmt)
                yield stmt
        except RecursionError as err:
            raise SQLParseError('Maximum recursion depth exceeded') from err

    def enable_grouping(self):
        _rw_unused = None
        self._grouping_rw = True

    def __init__(self, strip_semicolon=False):
        _rw_unused = None
        self.preprocess = []
        self.stmtprocess = []
        self.postprocess = []
        self._grouping_rw = False
        if strip_semicolon:
            self.stmtprocess.append(StripTrailingSemicolonFilter())
