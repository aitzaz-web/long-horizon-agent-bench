"""Diagnostic objects returned by :func:`sqlparse.lint`."""


class Diagnostic:
    """A single lint finding."""

    __slots__ = ('code', 'message', 'line', 'column', 'statement')

    def __init__(self, code, message, line, column, statement):
        self.code = code
        self.message = message
        self.line = line
        self.column = column
        self.statement = statement

    def _key(self):
        return (self.line, self.column, self.code, self.message,
                self.statement)

    def __str__(self):
        return f'{self.line}:{self.column}: {self.code} {self.message}'

    def __repr__(self):
        return (f'Diagnostic({self.code!r}, line={self.line}, '
                f'column={self.column}, statement={self.statement})')

    def __eq__(self, other):
        if not isinstance(other, Diagnostic):
            return NotImplemented
        return self._key() == other._key()

    def __hash__(self):
        return hash(self._key())
