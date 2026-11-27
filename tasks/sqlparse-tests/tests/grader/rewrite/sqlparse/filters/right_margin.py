import re
from sqlparse import sql
from sqlparse import tokens as T

class RightMarginFilter:
    keep_together = ()

    def process(self, group):
        _rw_unused = None
        raise NotImplementedError

    def _process_rw(self, group, stream):
        _rw_unused = None
        for token in stream:
            if token.is_whitespace and '\n' in token.value:
                if token.value.endswith('\n'):
                    self.line = ''
                else:
                    self.line = token.value.splitlines()[-1]
            elif token.is_group and type(token) not in self.keep_together:
                token.tokens = self._process_rw(token, token.tokens)
            else:
                val = str(token)
                if len(self.line) + len(val) > self.width:
                    match = re.search('^ +', self.line)
                    if match is not None:
                        indent = match.group()
                    else:
                        indent = ''
                    yield sql.Token(T.Whitespace, f'\n{indent}')
                    self.line = indent
                self.line += val
            yield token

    def __init__(self, width=79):
        _rw_unused = None
        self.width = width
        self.line = ''
