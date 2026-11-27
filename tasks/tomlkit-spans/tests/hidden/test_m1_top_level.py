"""Milestone 1: top-level key/value pairs."""

import io

import tomlkit
from tomlkit.toml_file import TOMLFile


def keys(container):
    return [(k.key, k.source_span) for k, _ in container.body if k is not None]


def test_span_is_a_four_tuple_of_ints():
    r"""Spec: For an item or key produced by parsing, `source_span` is a tuple of four
    Spec: integers `(line, col, end_line, end_col)`.
    """
    doc = tomlkit.parse('a = 1\n')
    span = doc['a'].source_span
    assert isinstance(span, tuple)
    assert len(span) == 4
    assert all(type(x) is int for x in span)


def test_spec_example_key_and_string_value():
    r"""Spec: Example: in `name = "x"` on line 3, the key `name` has span `(3, 0, 3, 4)` and
    Spec: the value `"x"` has span `(3, 7, 3, 10)`.
    """
    doc = tomlkit.parse('a = 1\nb = 2\nname = "x"\n')
    assert doc['name'].source_span == (3, 7, 3, 10)
    assert keys(doc)[2] == ('name', (3, 0, 3, 4))


def test_lines_from_one_columns_from_zero():
    r"""Spec: Lines count from 1. Columns count from 0.
    """
    doc = tomlkit.parse('x=1\n')
    assert doc['x'].source_span == (1, 2, 1, 3)
    assert keys(doc) == [('x', (1, 0, 1, 1))]


def test_end_is_exclusive():
    r"""Spec: The end is exclusive: `(end_line, end_col)` is the position just after the
    """
    doc = tomlkit.parse('abc = 12345\n')
    assert doc['abc'].source_span == (1, 6, 1, 11)
    assert keys(doc) == [('abc', (1, 0, 1, 3))]


def test_integer_float_bool_values():
    r"""Spec: A value's span covers the value exactly as written: strings include their
    Spec: quotes, arrays run from `[` to the matching `]`, inline tables run from `{` to
    Spec: the matching `}`, and numbers, booleans, dates and times cover their text.
    """
    src = ('i = -17\n'
           'h = 0xdead_beef\n'
           'f = 6.626e-34\n'
           'n = nan\n'
           'u = +inf\n'
           't = true\n'
           'b = false\n')
    doc = tomlkit.parse(src)
    assert doc['i'].source_span == (1, 4, 1, 7)
    assert doc['h'].source_span == (2, 4, 2, 15)
    assert doc['f'].source_span == (3, 4, 3, 13)
    assert doc['n'].source_span == (4, 4, 4, 7)
    assert doc['u'].source_span == (5, 4, 5, 8)
    assert doc.item('t').source_span == (6, 4, 6, 8)
    assert doc.item('b').source_span == (7, 4, 7, 9)


def test_dates_and_times():
    r"""Spec: A value's span covers the value exactly as written: strings include their
    Spec: quotes, arrays run from `[` to the matching `]`, inline tables run from `{` to
    Spec: the matching `}`, and numbers, booleans, dates and times cover their text.
    """
    src = ('odt = 1979-05-27T07:32:00-08:00\n'
           'ldt = 1979-05-27 07:32:00.999\n'
           'ld = 1979-05-27\n'
           'lt = 07:32:00\n')
    doc = tomlkit.parse(src)
    assert doc['odt'].source_span == (1, 6, 1, 31)
    assert doc['ldt'].source_span == (2, 6, 2, 29)
    assert doc['ld'].source_span == (3, 5, 3, 15)
    assert doc['lt'].source_span == (4, 5, 4, 13)


def test_date_followed_by_comment():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    """
    doc = tomlkit.parse('d = 1979-05-27   # birthday\n')
    assert doc['d'].source_span == (1, 4, 1, 14)


def test_basic_and_literal_strings_include_quotes():
    r"""Spec: A value's span covers the value exactly as written: strings include their
    """
    src = 's = "a\\tb\\u00e9"\nl = \'C:\\path\'\ne = ""\n'
    doc = tomlkit.parse(src)
    assert doc['s'].source_span == (1, 4, 1, 16)
    assert doc['l'].source_span == (2, 4, 2, 13)
    assert doc['e'].source_span == (3, 4, 3, 6)


def test_whitespace_and_comments_not_in_spans():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    Spec: A key's span covers the key exactly as written, including the quotes of a
    Spec: quoted key, without the whitespace around it.
    """
    src = '   key   =    "v"    # trailing comment\n'
    doc = tomlkit.parse(src)
    assert doc['key'].source_span == (1, 14, 1, 17)
    assert keys(doc) == [('key', (1, 3, 1, 6))]


def test_tab_indentation_and_tight_equals():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    Spec: a tab is one column wide.
    """
    doc = tomlkit.parse('\tk\t=\t1\nm=2#c\n')
    assert doc['k'].source_span == (1, 5, 1, 6)
    assert keys(doc)[0] == ('k', (1, 1, 1, 2))
    assert doc['m'].source_span == (2, 2, 2, 3)
    assert keys(doc)[1] == ('m', (2, 0, 2, 1))


def test_quoted_keys_include_quotes():
    r"""Spec: A key's span covers the key exactly as written, including the quotes of a
    Spec: quoted key, without the whitespace around it.
    """
    src = '"quoted key" = 1\n\'lit\' = 2\n"" = 3\n'
    doc = tomlkit.parse(src)
    assert keys(doc) == [('quoted key', (1, 0, 1, 12)),
                         ('lit', (2, 0, 2, 5)),
                         ('', (3, 0, 3, 2))]
    assert doc['quoted key'].source_span == (1, 15, 1, 16)


def test_bare_keys_with_dashes_and_digits():
    r"""Spec: A key's span covers the key exactly as written, including the quotes of a
    """
    doc = tomlkit.parse('bare-key_2 = 1\n1234 = 2\n')
    assert keys(doc) == [('bare-key_2', (1, 0, 1, 10)), ('1234', (2, 0, 2, 4))]


def test_line_numbers_after_blank_lines_and_comments():
    r"""Spec: The first character after a line break is at column 0 of the next line.
    """
    src = '# header comment\n\n\n  # indented comment\nlate = "x"\n\nlater = 2\n'
    doc = tomlkit.parse(src)
    assert doc['late'].source_span == (5, 7, 5, 10)
    assert doc['later'].source_span == (7, 8, 7, 9)
    assert keys(doc) == [('late', (5, 0, 5, 4)), ('later', (7, 0, 7, 5))]


def test_last_line_without_newline():
    r"""Spec: The end is exclusive: `(end_line, end_col)` is the position just after the
    """
    doc = tomlkit.parse('a = 1\nb = "end"')
    assert doc['b'].source_span == (2, 4, 2, 9)


def test_whitespace_and_comment_items_have_no_span():
    r"""Spec: Whitespace and comment items have `source_span` `None`.
    """
    doc = tomlkit.parse('# c\n\na = 1\n\n# d\n')
    trivia = [item for key, item in doc.body if key is None]
    assert trivia
    assert all(item.source_span is None for item in trivia)


def test_api_created_items_have_no_span():
    r"""Spec: For an item or key created through the API (for example `tomlkit.integer(1)`,
    Spec: `tomlkit.table()`, `tomlkit.key("a")`, or a plain Python value assigned into a
    Spec: document), `source_span` is `None`.
    """
    assert tomlkit.integer(1).source_span is None
    assert tomlkit.string('x').source_span is None
    assert tomlkit.table().source_span is None
    assert tomlkit.array().source_span is None
    assert tomlkit.inline_table().source_span is None
    assert tomlkit.key('a').source_span is None
    assert tomlkit.key(['a', 'b']).source_span is None
    doc = tomlkit.document()
    doc['x'] = 5
    doc.add('y', 'text')
    assert doc['x'].source_span is None
    assert doc['y'].source_span is None
    assert all(k.source_span is None for k, _ in doc.body if k is not None)


def test_snippet_helpers_are_api_not_parsing():
    r"""Spec: document), `source_span` is `None`. This includes items built from a text
    Spec: snippet by `tomlkit.value()`, `tomlkit.array()` and `tomlkit.key_value()`.
    """
    arr = tomlkit.value('[1, {a = 2}]')
    assert arr.source_span is None
    assert arr[0].source_span is None
    assert arr[1]['a'].source_span is None
    assert tomlkit.array('[1, 2]').source_span is None
    assert tomlkit.array('[1, 2]')[1].source_span is None
    k, v = tomlkit.key_value('a = "x"  # c')
    assert k.source_span is None
    assert v.source_span is None


def test_source_span_is_read_only():
    r"""Spec: Every item and every key has a read-only attribute `source_span`.
    """
    doc = tomlkit.parse('a = 1\n')
    item = doc['a']
    key = doc.body[0][0]
    for obj in (item, key):
        try:
            obj.source_span = (9, 9, 9, 9)
        except (AttributeError, TypeError):
            pass
        expected = (1, 4, 1, 5) if obj is item else (1, 0, 1, 1)
        assert obj.source_span == expected


def test_loads_and_bytes_input():
    r"""Spec: "Produced by parsing" means returned by `tomlkit.parse()`, `tomlkit.loads()`,
    Spec: `tomlkit.load()` or `TOMLFile.read()`. Input may be `str` or `bytes`; for
    Spec: `bytes`, positions refer to the decoded text.
    """
    src = 'a = 1\nb = "two"\n'
    assert tomlkit.loads(src)['b'].source_span == (2, 4, 2, 9)
    assert tomlkit.parse(src.encode())['b'].source_span == (2, 4, 2, 9)
    assert tomlkit.load(io.StringIO(src))['b'].source_span == (2, 4, 2, 9)


def test_tomlfile_read(tmp_path):
    r"""Spec: "Produced by parsing" means returned by `tomlkit.parse()`, `tomlkit.loads()`,
    Spec: `tomlkit.load()` or `TOMLFile.read()`. Input may be `str` or `bytes`; for
    """
    path = tmp_path / 'f.toml'
    path.write_bytes(b'title = "t"\nn = 3\n')
    doc = TOMLFile(str(path)).read()
    assert doc['n'].source_span == (2, 4, 2, 5)
    assert keys(doc) == [('title', (1, 0, 1, 5)), ('n', (2, 0, 2, 1))]


def test_output_byte_identical():
    r"""Spec: Output stays byte-identical to the input: for any document, `as_string()` of
    Spec: the parsed document (and `tomlkit.dumps()` of it) must return exactly the
    Spec: text that was parsed.
    """
    src = '# c\n  a   =  1   # x\n"q k" = \'v\'\nd = 1979-05-27  \n\n'
    doc = tomlkit.parse(src)
    assert doc.as_string() == src
    assert tomlkit.dumps(doc) == src
