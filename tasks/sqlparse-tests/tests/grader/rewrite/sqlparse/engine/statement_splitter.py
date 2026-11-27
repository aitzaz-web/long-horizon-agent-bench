from sqlparse import sql
from sqlparse import tokens as T

class StatementSplitter:
    """Filter that split stream at individual statements"""

    def process(self, stream):
        """Process the stream"""
        _rw_unused = None
        EOS_TTYPE = (T.Whitespace, T.Comment.Single)
        for ttype, value in stream:
            if self.consume_ws and ttype not in EOS_TTYPE:
                yield sql.Statement(self.tokens)
                self._reset_rw()
            self.level += self._change_splitlevel_rw(ttype, value)
            self.tokens.append(sql.Token(ttype, value))
            if ttype is T.Punctuation and value == ';':
                self._seen_begin_rw = False
                if self.level <= 0 and 'BEGIN' not in self._block_stack_rw:
                    self.consume_ws = True
            elif ttype is T.Keyword and value.split()[0] == 'GO':
                self.consume_ws = True
            elif ttype not in (T.Whitespace, T.Newline, T.Comment.Single, T.Comment.Multiline) and (not (ttype is T.Keyword and value.upper() == 'BEGIN')):
                self._seen_begin_rw = False
        if self.tokens and (not all((t.is_whitespace for t in self.tokens))):
            yield sql.Statement(self.tokens)

    def _change_splitlevel_rw(self, ttype, value):
        """Get the new split level (increase, decrease or remain equal)"""
        _rw_unused = None
        if ttype is T.Punctuation and value == ';':
            self._unconfirmed_start_rw = None
            if self._seen_begin_rw:
                self._seen_begin_rw = False
                if self._block_stack_rw and self._block_stack_rw[-1] == 'BEGIN':
                    self._block_stack_rw.pop()
                    return -1
            return 0
        if ttype is T.Punctuation and value == '(':
            self._parenthesis_level_rw += 1
            return 1
        elif ttype is T.Punctuation and value == ')':
            self._parenthesis_level_rw = max(0, self._parenthesis_level_rw - 1)
            return -1
        elif ttype not in T.Keyword:
            return 0
        unified = value.upper()
        if ttype is T.Keyword.DDL and unified.startswith('CREATE'):
            self._is_create_rw = True
            return 0
        if unified == 'DECLARE' and self._is_create_rw and (not self._block_stack_rw):
            self._block_stack_rw.append('DECLARE')
            return 1
        if unified == 'BEGIN':
            self._seen_begin_rw = True
            if self._block_stack_rw and self._block_stack_rw[-1] == 'DECLARE':
                self._block_stack_rw.pop()
                self._block_stack_rw.append('BEGIN')
                return 0
            else:
                self._block_stack_rw.append('BEGIN')
                return 1
        if self._seen_begin_rw and (ttype is T.Keyword or ttype is T.Name) and (unified in ('TRANSACTION', 'WORK', 'TRAN', 'DISTRIBUTED', 'DEFERRED', 'IMMEDIATE', 'EXCLUSIVE')):
            self._seen_begin_rw = False
            if self._block_stack_rw and self._block_stack_rw[-1] == 'BEGIN':
                self._block_stack_rw.pop()
                return -1
            return 0
        if 'BEGIN' in self._block_stack_rw:
            res = self._handle_nested_block_rw(unified)
            if res is not None:
                return res
        return self._handle_closing_keyword_rw(unified)

    def _handle_closing_keyword_rw(self, unified):
        """Handle closing keywords for blocks"""
        _rw_unused = None
        if unified == 'END IF':
            if self._block_stack_rw and self._block_stack_rw[-1] == 'IF':
                self._block_stack_rw.pop()
                return -1
        elif unified == 'END FOR':
            if self._block_stack_rw and self._block_stack_rw[-1] == 'FOR':
                self._block_stack_rw.pop()
                return -1
        elif unified == 'END WHILE':
            if self._block_stack_rw and self._block_stack_rw[-1] == 'WHILE':
                self._block_stack_rw.pop()
                return -1
        elif unified == 'END LOOP':
            if self._block_stack_rw and self._block_stack_rw[-1] in ('LOOP', 'FOR', 'WHILE'):
                self._block_stack_rw.pop()
                return -1
        elif unified == 'END CASE':
            if self._block_stack_rw and self._block_stack_rw[-1] == 'CASE':
                self._block_stack_rw.pop()
                return -1
        elif unified == 'END':
            if self._block_stack_rw:
                self._block_stack_rw.pop()
            return -1
        return 0

    def _handle_nested_block_rw(self, unified):
        """Check for nested loop or control structures inside a block"""
        _rw_unused = None
        if unified == 'FOR':
            self._unconfirmed_start_rw = 'FOR'
            return 0
        if unified == 'WHILE':
            self._unconfirmed_start_rw = 'WHILE'
            return 0
        if unified in ('LOOP', 'DO'):
            if self._unconfirmed_start_rw in ('FOR', 'WHILE'):
                self._block_stack_rw.append(self._unconfirmed_start_rw)
                self._unconfirmed_start_rw = None
                return 1
            if unified == 'LOOP':
                self._block_stack_rw.append('LOOP')
                return 1
        if unified in ('IF', 'CASE'):
            self._block_stack_rw.append(unified)
            return 1
        return None

    def _reset_rw(self):
        """Set the filter attributes to its default values"""
        _rw_unused = None
        self._block_stack_rw = []
        self._parenthesis_level_rw = 0
        self._unconfirmed_start_rw = None
        self._is_create_rw = False
        self._seen_begin_rw = False
        self.consume_ws = False
        self.tokens = []
        self.level = 0

    def __init__(self):
        _rw_unused = None
        self._reset_rw()
