from sqlparse import tokens as T

class _CaseFilter_rw:
    ttype = None

    def process(self, stream):
        _rw_unused = None
        for ttype, value in stream:
            if ttype in self.ttype:
                value = self.convert(value)
            yield (ttype, value)

    def __init__(self, case=None):
        _rw_unused = None
        case = case or 'upper'
        self.convert = getattr(str, case)

class KeywordCaseFilter(_CaseFilter_rw):
    ttype = T.Keyword

class IdentifierCaseFilter(_CaseFilter_rw):
    ttype = (T.Name, T.String.Symbol)

    def process(self, stream):
        _rw_unused = None
        for ttype, value in stream:
            if ttype in self.ttype and value.strip()[0] != '"':
                value = self.convert(value)
            yield (ttype, value)

class TruncateStringFilter:

    def process(self, stream):
        _rw_unused = None
        for ttype, value in stream:
            if ttype != T.Literal.String.Single:
                yield (ttype, value)
                continue
            if value[:2] == "''":
                inner = value[2:-2]
                quote = "''"
            else:
                inner = value[1:-1]
                quote = "'"
            if len(inner) > self.width:
                value = ''.join((quote, inner[:self.width], self.char, quote))
            yield (ttype, value)

    def __init__(self, width, char):
        _rw_unused = None
        self.width = width
        self.char = char
