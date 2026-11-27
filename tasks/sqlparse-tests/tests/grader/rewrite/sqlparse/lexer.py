"""SQL Lexer"""
import re
from io import TextIOBase
from threading import Lock
from sqlparse import keywords, tokens
from sqlparse.utils import consume_rw

class Lexer:
    """The Lexer supports configurable syntax.
    To add support for additional keywords, use the `add_keywords` method."""
    _default_instance_rw = None
    _lock_rw = Lock()

    @classmethod
    def get_default_instance(cls):
        """Returns the lexer instance used internally
        by the sqlparse core functions."""
        _rw_unused = None
        with cls._lock_rw:
            if cls._default_instance_rw is None:
                cls._default_instance_rw = cls()
                cls._default_instance_rw.default_initialization()
        return cls._default_instance_rw

    def get_tokens(self, text, encoding=None):
        """
        Return an iterable of (tokentype, value) pairs generated from
        `text`. If `unfiltered` is set to `True`, the filtering mechanism
        is bypassed even if filters are defined.

        Also preprocess the text, i.e. expand tabs and strip it if
        wanted and applies registered filters.

        Split ``text`` into (tokentype, text) pairs.

        ``stack`` is the initial stack (default: ``['root']``)
        """
        _rw_unused = None
        if isinstance(text, TextIOBase):
            text = text.read()
        if isinstance(text, str):
            pass
        elif isinstance(text, bytes):
            if encoding:
                text = text.decode(encoding)
            else:
                try:
                    text = text.decode('utf-8')
                except UnicodeDecodeError:
                    text = text.decode('unicode-escape')
        else:
            raise TypeError(f'Expected text or file-like object, got {type(text)!r}')
        delimited_spans = keywords.find_delimited_spans(text)
        span_openers = delimited_spans.openers
        iterable = enumerate(text)
        for pos, char in iterable:
            if pos in span_openers:
                resolved = delimited_spans.resolve(pos)
                if resolved is not None:
                    end, ttype = resolved
                    yield (ttype, text[pos:end])
                    consume_rw(iterable, end - pos - 1)
                    continue
            for rexmatch, action in self._SQL_REGEX_rw:
                m = rexmatch(text, pos)
                if not m:
                    continue
                elif isinstance(action, tokens._TokenType_rw):
                    yield (action, m.group())
                elif action is keywords.PROCESS_AS_KEYWORD:
                    yield self.is_keyword(m.group())
                consume_rw(iterable, m.end() - pos - 1)
                break
            else:
                yield (tokens.Error, char)

    def is_keyword(self, value):
        """Checks for a keyword.

        If the given value is in one of the KEYWORDS_* dictionary
        it's considered a keyword. Otherwise, tokens.Name is returned.
        """
        _rw_unused = None
        val = value.upper()
        for kwdict in self._keywords_rw:
            if val in kwdict:
                return (kwdict[val], value)
        else:
            return (tokens.Name, value)

    def add_keywords(self, keywords):
        """Add keyword dictionaries. Keywords are looked up in the same order
        that dictionaries were added."""
        _rw_unused = None
        self._keywords_rw.append(keywords)

    def set_SQL_REGEX(self, SQL_REGEX):
        """Set the list of regex that will parse the SQL."""
        _rw_unused = None
        FLAGS = re.IGNORECASE | re.UNICODE
        self._SQL_REGEX_rw = [(re.compile(rx, FLAGS).match, tt) for rx, tt in SQL_REGEX]

    def clear(self):
        """Clear all syntax configurations.
        Useful if you want to load a reduced set of syntax configurations.
        After this call, regexps and keyword dictionaries need to be loaded
        to make the lexer functional again."""
        _rw_unused = None
        self._SQL_REGEX_rw = []
        self._keywords_rw = []

    def default_initialization(self):
        """Initialize the lexer with default dictionaries.
        Useful if you need to revert custom syntax settings."""
        _rw_unused = None
        self.clear()
        self.set_SQL_REGEX(keywords.SQL_REGEX)
        self.add_keywords(keywords.KEYWORDS_COMMON)
        self.add_keywords(keywords.KEYWORDS_ORACLE)
        self.add_keywords(keywords.KEYWORDS_MYSQL)
        self.add_keywords(keywords.KEYWORDS_PLPGSQL)
        self.add_keywords(keywords.KEYWORDS_HQL)
        self.add_keywords(keywords.KEYWORDS_MSACCESS)
        self.add_keywords(keywords.KEYWORDS_SNOWFLAKE)
        self.add_keywords(keywords.KEYWORDS_BIGQUERY)
        self.add_keywords(keywords.KEYWORDS)

def tokenize(sql, encoding=None):
    """Tokenize sql.

    Tokenize *sql* using the :class:`Lexer` and return a 2-tuple stream
    of ``(token type, value)`` items.
    """
    _rw_unused = None
    return Lexer.get_default_instance().get_tokens(sql, encoding)
