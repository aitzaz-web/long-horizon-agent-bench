"""Milestone 4: multi-line strings, CRLF line breaks, non-ASCII text."""

import tomlkit


def keys(container):
    body = container.body if hasattr(container, 'body') else container.value.body
    return [(k.key, k.source_span) for k, _ in body if k is not None]


def test_multiline_basic_string_includes_delimiters():
    'Spec: Multi-line string spans include the delimiters: a `"""..."""` or `\'\'\'...\'\'\'`\nSpec: value spans from the first character of the opening delimiter to just after\nSpec: the closing delimiter.\n'
    doc = tomlkit.parse('s = """\nhello\nworld"""\nn = 1\n')
    assert doc['s'].source_span == (1, 4, 3, 8)
    assert doc['n'].source_span == (4, 4, 4, 5)


def test_multiline_literal_string_single_line():
    'Spec: Multi-line string spans include the delimiters: a `"""..."""` or `\'\'\'...\'\'\'`\n'
    doc = tomlkit.parse('l = \'\'\'it\'s "x"\'\'\'\n')
    assert doc['l'].source_span == (1, 4, 1, 18)


def test_multiline_string_with_line_continuation():
    r"""Spec: value spans from the first character of the opening delimiter to just after
    Spec: the closing delimiter.
    """
    doc = tomlkit.parse('c = """\\\n    a \\\n    b"""\n')
    assert doc['c'].source_span == (1, 4, 3, 8)


def test_multiline_string_with_inner_quotes_at_end():
    r"""Spec: the closing delimiter.
    """
    doc = tomlkit.parse('q = """"x""""\nr = \'\'\'a\'\'\'\'\'\n')
    assert doc['q'].source_span == (1, 4, 1, 13)
    assert doc['r'].source_span == (2, 4, 2, 13)


def test_multiline_string_as_last_value_of_table():
    'Spec: A table\'s span runs from the start of its header (the first `[`) to the end\nSpec: Multi-line string spans include the delimiters: a `"""..."""` or `\'\'\'...\'\'\'`\n'
    doc = tomlkit.parse("[t]\nm = '''\nx\n'''   # c\n")
    assert doc['t'].source_span == (1, 0, 4, 3)
    assert doc['t']['m'].source_span == (2, 4, 4, 3)


def test_multiline_string_in_array():
    'Spec: Every value has a span, including values inside arrays and inline tables, at\nSpec: Multi-line string spans include the delimiters: a `"""..."""` or `\'\'\'...\'\'\'`\n'
    doc = tomlkit.parse('a = [\n  """x\ny""",\n  2,\n]\n')
    assert doc['a'][0].source_span == (2, 2, 3, 4)
    assert doc['a'][1].source_span == (4, 2, 4, 3)


def test_crlf_counts_as_one_line_break():
    r"""Spec: A line break is `"\n"` or `"\r\n"`. `"\r\n"` counts as one line break, and the
    Spec: `"\r"` is not part of any line's columns. The first character after a line
    Spec: break is at column 0 of the next line.
    """
    doc = tomlkit.parse('a = 1\r\nb = "x"\r\n\r\nc = 3\r\n')
    assert doc['a'].source_span == (1, 4, 1, 5)
    assert doc['b'].source_span == (2, 4, 2, 7)
    assert doc['c'].source_span == (4, 4, 4, 5)
    assert keys(doc) == [('a', (1, 0, 1, 1)), ('b', (2, 0, 2, 1)),
                         ('c', (4, 0, 4, 1))]


def test_crlf_inside_multiline_string():
    r"""Spec: A line break is `"\n"` or `"\r\n"`. `"\r\n"` counts as one line break, and the
    Spec: `"\r"` is not part of any line's columns. The first character after a line
    """
    doc = tomlkit.parse('m = """\r\nl1\r\nl2"""\r\nz = 1\r\n')
    assert doc['m'].source_span == (1, 4, 3, 5)
    assert doc['z'].source_span == (4, 4, 4, 5)


def test_crlf_tables_and_arrays():
    r"""Spec: A line break is `"\n"` or `"\r\n"`. `"\r\n"` counts as one line break, and the
    Spec: A table's span runs from the start of its header (the first `[`) to the end
    """
    src = '[t]\r\nk = [\r\n  1,\r\n  2,\r\n]\r\n[[u]]\r\nv = 1\r\n'
    doc = tomlkit.parse(src)
    assert doc['t'].source_span == (1, 0, 5, 1)
    assert doc['t']['k'].source_span == (2, 4, 5, 1)
    assert doc['t']['k'][1].source_span == (4, 2, 4, 3)
    assert doc['u'][0].source_span == (6, 0, 7, 5)
    assert doc.as_string() == src


def test_mixed_lf_and_crlf():
    r"""Spec: A line break is `"\n"` or `"\r\n"`. `"\r\n"` counts as one line break, and the
    """
    doc = tomlkit.parse('a = 1\nb = 2\r\nc = 3\n  d = 4')
    assert doc['c'].source_span == (3, 4, 3, 5)
    assert doc['d'].source_span == (4, 6, 4, 7)


def test_crlf_bytes_input():
    r"""Spec: `bytes`, positions refer to the decoded text.
    Spec: `"\r"` is not part of any line's columns. The first character after a line
    """
    doc = tomlkit.parse(b'x = "\xc3\xa9"\r\ny = 22\r\n')
    assert doc['x'].source_span == (1, 4, 1, 7)
    assert doc['y'].source_span == (2, 4, 2, 6)


def test_columns_count_characters_not_bytes():
    r"""Spec: Columns count characters, not bytes. A character is one Python `str` element
    Spec: of the decoded text, so `"é"`, `"日"` and `"😀"` are each one column wide, and a
    """
    doc = tomlkit.parse('k = "日本語"  \nt = {a = "ü", b = 2}\n')
    assert doc['k'].source_span == (1, 4, 1, 9)
    assert keys(doc['t']) == [('a', (2, 5, 2, 6)), ('b', (2, 14, 2, 15))]
    assert doc['t']['b'].source_span == (2, 18, 2, 19)


def test_astral_characters_are_one_column():
    r"""Spec: of the decoded text, so `"é"`, `"日"` and `"😀"` are each one column wide, and a
    """
    doc = tomlkit.parse('e = ["😀", 2]\n"😀k" = "😀😀"\n')
    assert doc['e'][0].source_span == (1, 5, 1, 8)
    assert doc['e'][1].source_span == (1, 10, 1, 11)
    assert keys(doc)[1] == ('😀k', (2, 0, 2, 4))
    assert doc['😀k'].source_span == (2, 7, 2, 11)


def test_non_ascii_quoted_keys():
    r"""Spec: A key's span covers the key exactly as written, including the quotes of a
    Spec: Columns count characters, not bytes. A character is one Python `str` element
    """
    doc = tomlkit.parse('"ключ" = 2\n["таблица"]\n"é" = 1\n')
    assert keys(doc) == [('ключ', (1, 0, 1, 6)), ('таблица', (2, 1, 2, 10))]
    assert doc['ключ'].source_span == (1, 9, 1, 10)
    assert doc['таблица'].source_span == (2, 0, 3, 7)


def test_bytes_input_with_non_ascii():
    r"""Spec: `tomlkit.load()` or `TOMLFile.read()`. Input may be `str` or `bytes`; for
    Spec: `bytes`, positions refer to the decoded text.
    """
    doc = tomlkit.parse('k = "é"\nv = [1, "ß", 3]\n'.encode())
    assert doc['k'].source_span == (1, 4, 1, 7)
    assert doc['v'][2].source_span == (2, 13, 2, 14)


def test_non_ascii_multiline_string():
    'Spec: Multi-line string spans include the delimiters: a `"""..."""` or `\'\'\'...\'\'\'`\nSpec: Columns count characters, not bytes. A character is one Python `str` element\n'
    doc = tomlkit.parse('m = """\nñandú\nfin"""\nz = "ж"\n')
    assert doc['m'].source_span == (1, 4, 3, 6)
    assert doc['z'].source_span == (4, 4, 4, 7)


def test_round_trip_crlf_and_unicode():
    r"""Spec: Output stays byte-identical to the input: for any document, `as_string()` of
    Spec: the parsed document (and `tomlkit.dumps()` of it) must return exactly the
    """
    src = '# ü\r\n"ключ" = """\r\n日本\r\n"""\r\n[t]\r\na = [\'😀\']\r\n'
    doc = tomlkit.parse(src)
    assert doc.as_string() == src
    assert tomlkit.dumps(doc) == src
