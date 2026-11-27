from sqlparse import sql
from sqlparse import tokens as T

class OutputFilter:
    varname_prefix = ''

    def process(self, stmt):
        _rw_unused = None
        self.count += 1
        if self.count > 1:
            varname = f'{self.varname}{self.count}'
        else:
            varname = self.varname
        has_nl = len(str(stmt).strip().splitlines()) > 1
        stmt.tokens = self._process_rw(stmt.tokens, varname, has_nl)
        return stmt

    def _process_rw(self, stream, varname, has_nl):
        _rw_unused = None
        raise NotImplementedError

    def __init__(self, varname='sql'):
        _rw_unused = None
        self.varname = self.varname_prefix + varname
        self.count = 0

class OutputPythonFilter(OutputFilter):

    def _process_rw(self, stream, varname, has_nl):
        _rw_unused = None
        if self.count > 1:
            yield sql.Token(T.Whitespace, '\n')
        yield sql.Token(T.Name, varname)
        yield sql.Token(T.Whitespace, ' ')
        yield sql.Token(T.Operator, '=')
        yield sql.Token(T.Whitespace, ' ')
        if has_nl:
            yield sql.Token(T.Operator, '(')
        yield sql.Token(T.Text, "'")
        for token in stream:
            if token.is_whitespace and '\n' in token.value:
                yield sql.Token(T.Text, " '")
                yield sql.Token(T.Whitespace, '\n')
                yield sql.Token(T.Whitespace, ' ' * (len(varname) + 4))
                yield sql.Token(T.Text, "'")
                after_lb = token.value.split('\n', 1)[1]
                if after_lb:
                    yield sql.Token(T.Whitespace, after_lb)
                continue
            else:
                token.value = token.value.replace('\\', '\\\\').replace("'", "\\'")
            yield sql.Token(T.Text, token.value)
        yield sql.Token(T.Text, "'")
        if has_nl:
            yield sql.Token(T.Operator, ')')

class OutputPHPFilter(OutputFilter):
    varname_prefix = '$'

    def _process_rw(self, stream, varname, has_nl):
        _rw_unused = None
        if self.count > 1:
            yield sql.Token(T.Whitespace, '\n')
        yield sql.Token(T.Name, varname)
        yield sql.Token(T.Whitespace, ' ')
        if has_nl:
            yield sql.Token(T.Whitespace, ' ')
        yield sql.Token(T.Operator, '=')
        yield sql.Token(T.Whitespace, ' ')
        yield sql.Token(T.Text, '"')
        for token in stream:
            if token.is_whitespace and '\n' in token.value:
                yield sql.Token(T.Text, ' ";')
                yield sql.Token(T.Whitespace, '\n')
                yield sql.Token(T.Name, varname)
                yield sql.Token(T.Whitespace, ' ')
                yield sql.Token(T.Operator, '.=')
                yield sql.Token(T.Whitespace, ' ')
                yield sql.Token(T.Text, '"')
                after_lb = token.value.split('\n', 1)[1]
                if after_lb:
                    yield sql.Token(T.Whitespace, after_lb)
                continue
            else:
                token.value = token.value.replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$')
            yield sql.Token(T.Text, token.value)
        yield sql.Token(T.Text, '"')
        yield sql.Token(T.Punctuation, ';')
