"""Represent parsed SQL using only documented, public token interfaces."""
from sqlparse import sql


def describe(token):
    result = {
        'class': type(token).__name__, 'value': str(token),
        'ttype': str(token.ttype), 'normalized': token.normalized,
        'flags': [token.is_group, token.is_keyword, token.is_whitespace,
                  token.is_newline],
    }
    if isinstance(token, sql.TokenList):
        result['names'] = [token.get_name(), token.get_real_name(),
                           token.get_alias(), token.get_parent_name(), token.has_alias()]
        result['children'] = [describe(t) for t in token.tokens]
    if isinstance(token, sql.Statement):
        result['statement_type'] = token.get_type()
    if isinstance(token, sql.Identifier):
        result['identifier'] = [token.is_wildcard(), token.get_typecast(),
                                token.get_ordering(),
                                [[str(t) for t in idx] for idx in token.get_array_indices()]]
    if isinstance(token, sql.IdentifierList):
        result['identifiers'] = [str(t) for t in token.get_identifiers()]
    if isinstance(token, sql.Function):
        result['parameters'] = [str(t) for t in token.get_parameters()]
        if any(isinstance(t, sql.Over) for t in token.tokens):
            result['window'] = str(token.get_window())
    if isinstance(token, sql.Comparison):
        result['sides'] = [str(token.left), str(token.right)]
    if isinstance(token, sql.Comment):
        result['multiline'] = bool(token.is_multiline())
    if isinstance(token, sql.Case):
        result['cases'] = [[[None if c is None else [str(t) for t in c],
                            [str(t) for t in v]]
                           for c, v in token.get_cases(skip_ws=skip)]
                          for skip in (False, True)]
    return result
