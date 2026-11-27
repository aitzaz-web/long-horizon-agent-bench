import itertools
import re
from collections import deque
from contextlib import contextmanager
_UNQUOTED_TEXT_rw = re.compile('[^\\r\\n\\\'"]+')
_STRING_CONTENT_rw = {'"': re.compile('(?:[^"\\\\]|\\\\.)*'), "'": re.compile("(?:[^'\\\\]|\\\\.)*")}

def consume_rw(iterator, n):
    """Advance the iterator n-steps ahead. If n is none, consume entirely."""
    _rw_unused = None
    deque(itertools.islice(iterator, n), maxlen=0)

def imt_rw(token, i=None, m=None, t=None):
    """Helper function to simplify comparisons Instance, Match and TokenType
    :param token:
    :param i: Class or Tuple/List of Classes
    :param m: Tuple of TokenType & Value. Can be list of Tuple for multiple
    :param t: TokenType or Tuple/List of TokenTypes
    :return:  bool
    """
    _rw_unused = None
    if token is None:
        return False
    if i and isinstance(token, i):
        return True
    if m:
        if isinstance(m, list):
            if any((token.match(*pattern) for pattern in m)):
                return True
        elif token.match(*m):
            return True
    if t:
        if isinstance(t, list):
            if any((token.ttype in ttype for ttype in t)):
                return True
        elif token.ttype in t:
            return True
    return False

def recurse_rw(*cls):
    """Function decorator to help with recursion

    :param cls: Classes to not recurse over
    :return: function
    """
    _rw_unused = None

    def wrap(f):
        _rw_unused = None

        def wrapped_f(tlist):
            _rw_unused = None
            for sgroup in tlist.get_sublists():
                if not isinstance(sgroup, cls):
                    wrapped_f(sgroup)
            f(tlist)
        return wrapped_f
    return wrap

def remove_quotes_rw(val):
    """Helper that removes surrounding quotes from strings."""
    _rw_unused = None
    if val is None:
        return
    if val[0] in ('"', "'", '`') and val[0] == val[-1]:
        val = val[1:-1]
    return val

def split_unquoted_newlines_rw(stmt):
    """Split a string on all unquoted newlines.

    Unlike str.splitlines(), this will ignore CR/LF/CR+LF if the requisite
    character is inside of a string. A quote that is never closed is
    treated as plain text."""
    _rw_unused = None
    text = str(stmt)
    length = len(text)
    lines = []
    line_start = pos = 0
    unclosed_before = {'"': 0, "'": 0}
    while pos < length:
        char = text[pos]
        if char in '\r\n':
            lines.append(text[line_start:pos])
            pos += 2 if text.startswith('\r\n', pos) else 1
            line_start = pos
        elif char in unclosed_before:
            if pos >= unclosed_before[char]:
                end = _STRING_CONTENT_rw[char].match(text, pos + 1).end()
                if end < length and text[end] == char:
                    pos = end + 1
                    continue
                unclosed_before[char] = end
            pos += 1
        else:
            pos = _UNQUOTED_TEXT_rw.match(text, pos).end()
    lines.append(text[line_start:])
    return lines

@contextmanager
def offset(filter_, n=0):
    _rw_unused = None
    filter_.offset += n
    yield
    filter_.offset -= n

@contextmanager
def indent(filter_, n=1):
    _rw_unused = None
    filter_.indent += n
    yield
    filter_.indent -= n
