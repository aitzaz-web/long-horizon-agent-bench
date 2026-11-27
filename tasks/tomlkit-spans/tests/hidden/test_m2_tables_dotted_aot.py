"""Milestone 2: tables, dotted keys, arrays of tables."""

import tomlkit


def keys(container):
    body = container.body if hasattr(container, 'body') else container.value.body
    return [(k.key, k.source_span) for k, _ in body if k is not None]


def test_table_spans_header_to_last_value():
    r"""Spec: A table's span runs from the start of its header (the first `[`) to the end
    Spec: of its last value.
    Spec: Comments and surrounding whitespace are not part of any span.
    """
    src = ('[server]\n'
           'host = "x"\n'
           'port = 80  # c\n'
           '\n'
           '# comment\n'
           '[other]\n'
           'k = 1\n')
    doc = tomlkit.parse(src)
    assert doc['server'].source_span == (1, 0, 3, 9)
    assert doc['other'].source_span == (6, 0, 7, 5)


def test_table_header_keys():
    r"""Spec: The keys of a table header span their parts of the header: in `[a.b]` on
    Spec: line 1, the key `a` has span `(1, 1, 1, 2)` and the key `b` has span
    Spec: `(1, 3, 1, 4)`.
    """
    doc = tomlkit.parse('[a.b]\nx = 1\n')
    assert keys(doc) == [('a', (1, 1, 1, 2))]
    assert keys(doc['a']) == [('b', (1, 3, 1, 4))]
    assert doc['a']['b'].source_span == (1, 0, 2, 5)


def test_simple_header_key():
    r"""Spec: The keys of a table header span their parts of the header: in `[a.b]` on
    """
    doc = tomlkit.parse('x = 0\n\n[server]\nport = 1\n')
    assert keys(doc) == [('x', (1, 0, 1, 1)), ('server', (3, 1, 3, 7))]


def test_empty_table_spans_only_header():
    r"""Spec: A table whose section has no key/value lines spans only its header, ending
    Spec: just after the closing `]`.
    """
    doc = tomlkit.parse('[empty]\n[commented]   # just a comment\n\n# more\n[x]\n')
    assert doc['empty'].source_span == (1, 0, 1, 7)
    assert doc['commented'].source_span == (2, 0, 2, 11)
    assert doc['x'].source_span == (5, 0, 5, 3)


def test_header_with_whitespace_and_quotes():
    r"""Spec: A key's span covers the key exactly as written, including the quotes of a
    Spec: quoted key, without the whitespace around it.
    Spec: A table whose section has no key/value lines spans only its header, ending
    """
    doc = tomlkit.parse('[ a . b ]\n["q k".\'l\']\n')
    assert keys(doc)[0] == ('a', (1, 2, 1, 3))
    assert keys(doc['a']) == [('b', (1, 6, 1, 7))]
    assert doc['a']['b'].source_span == (1, 0, 1, 9)
    assert keys(doc)[1] == ('q k', (2, 1, 2, 6))
    assert keys(doc['q k']) == [('l', (2, 7, 2, 10))]
    assert doc['q k']['l'].source_span == (2, 0, 2, 11)


def test_header_comment_and_value_comment_excluded():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    """
    doc = tomlkit.parse('[t] # header comment\nk = 1 # value comment\n')
    assert doc['t'].source_span == (1, 0, 2, 5)


def test_subtables_not_part_of_parent_span():
    r"""Spec: Its last value is the last value written in that table's own section: the
    Spec: key/value lines between its header and the next table header, including
    Spec: values of dotted keys. Tables defined by later headers (such as `[a.b]` after
    Spec: `[a]`) are not part of the parent's span.
    """
    src = '[a]\nx = 1\n[a.b]\ny = 2\n[a.b.c]\nz = 3\n'
    doc = tomlkit.parse(src)
    assert doc['a'].source_span == (1, 0, 2, 5)
    assert doc['a']['b'].source_span == (3, 0, 4, 5)
    assert doc['a']['b']['c'].source_span == (5, 0, 6, 5)
    assert keys(doc['a']) == [('x', (2, 0, 2, 1)), ('b', (3, 3, 3, 4))]
    assert keys(doc['a']['b']) == [('y', (4, 0, 4, 1)), ('c', (5, 5, 5, 6))]


def test_parent_with_no_own_values_before_subtable():
    r"""Spec: A table whose section has no key/value lines spans only its header, ending
    Spec: Tables defined by later headers (such as `[a.b]` after
    """
    doc = tomlkit.parse('[a]\n[a.b]\ny = 2\n')
    assert doc['a'].source_span == (1, 0, 1, 3)
    assert doc['a']['b'].source_span == (2, 0, 3, 5)


def test_table_ending_in_multiline_array():
    r"""Spec: A table's span runs from the start of its header (the first `[`) to the end
    Spec: of its last value.
    """
    doc = tomlkit.parse('[t]\narr = [\n  1,\n]\n\n[u]\n')
    assert doc['t'].source_span == (1, 0, 4, 1)


def test_spec_dotted_key_example():
    r"""Spec: A dotted key such as `a.b.c = 1` is stored as separate keys (`a`, `b`, `c`)
    Spec: in the document tree. Each of those keys spans only its own part: in
    Spec: `a.b.c = 1` on line 1, `b` has span `(1, 2, 1, 3)`.
    """
    doc = tomlkit.parse('a.b.c = 1\n')
    assert keys(doc) == [('a', (1, 0, 1, 1))]
    assert keys(doc['a']) == [('b', (1, 2, 1, 3))]
    assert keys(doc['a']['b']) == [('c', (1, 4, 1, 5))]
    assert doc['a']['b']['c'].source_span == (1, 8, 1, 9)


def test_dotted_key_tables_are_implicit():
    r"""Spec: Implicit tables have `source_span` `None`. A table is implicit when no header
    Spec: names it: the parent tables implied by a header (like `a` in `[a.b]`) and the
    Spec: tables created by dotted keys (like `a` and `b` in `a.b.c = 1`, at any level,
    Spec: including inside inline tables). Their keys still have spans.
    """
    doc = tomlkit.parse('a.b.c = 1\n[t]\nx.y = 2\n')
    assert doc['a'].source_span is None
    assert doc['a']['b'].source_span is None
    assert doc['t']['x'].source_span is None
    assert keys(doc['t']) == [('x', (3, 0, 3, 1))]
    assert keys(doc['t']['x']) == [('y', (3, 2, 3, 3))]
    assert doc['t']['x']['y'].source_span == (3, 6, 3, 7)


def test_header_parent_table_is_implicit():
    r"""Spec: Implicit tables have `source_span` `None`. A table is implicit when no header
    Spec: names it: the parent tables implied by a header (like `a` in `[a.b]`) and the
    """
    doc = tomlkit.parse('[a.b.c]\nv = 1\n')
    assert doc['a'].source_span is None
    assert doc['a']['b'].source_span is None
    assert doc['a']['b']['c'].source_span == (1, 0, 2, 5)
    assert keys(doc['a']['b']) == [('c', (1, 5, 1, 6))]


def test_dotted_key_with_spaces_and_quotes():
    r"""Spec: A key's span covers the key exactly as written, including the quotes of a
    Spec: quoted key, without the whitespace around it.
    """
    doc = tomlkit.parse('x . "y z" . w = 2\n')
    assert keys(doc) == [('x', (1, 0, 1, 1))]
    assert keys(doc['x']) == [('y z', (1, 4, 1, 9))]
    assert keys(doc['x']['y z']) == [('w', (1, 12, 1, 13))]
    assert doc['x']['y z']['w'].source_span == (1, 16, 1, 17)


def test_table_ending_in_dotted_key_value():
    r"""Spec: key/value lines between its header and the next table header, including
    Spec: values of dotted keys. Tables defined by later headers (such as `[a.b]` after
    """
    doc = tomlkit.parse('[t]\nz = 2\na.b = "long"\n# trailing\n')
    assert doc['t'].source_span == (1, 0, 3, 12)


def test_aot_entries_and_whole_array():
    r"""Spec: Each array-of-tables entry is a table with its own span, from the first `[`
    Spec: of its `[[...]]` header to the end of its last value, by the same rules.
    Spec: The array of tables itself spans from the start of its first entry to the
    Spec: end of its last entry.
    """
    src = ('[[fruit]]\n'
           'name = "apple"\n'
           '\n'
           '[fruit.physical]\n'
           'color = "red"\n'
           '\n'
           '[[fruit]]\n'
           'name = "banana"\n')
    doc = tomlkit.parse(src)
    fruit = doc['fruit']
    assert fruit[0].source_span == (1, 0, 2, 14)
    assert fruit[1].source_span == (7, 0, 8, 15)
    assert fruit.source_span == (1, 0, 8, 15)
    assert fruit[0]['physical'].source_span == (4, 0, 5, 13)
    assert fruit[0]['name'].source_span == (2, 7, 2, 14)
    assert fruit[1]['name'].source_span == (8, 7, 8, 15)


def test_aot_key_from_first_header():
    r"""Spec: The key of an array of tables is the key written in its first `[[...]]`
    Spec: header.
    """
    doc = tomlkit.parse('top = 1\n[[ items ]]\nv = 1\n[[ items ]]\nv = 2\n')
    assert keys(doc) == [('top', (1, 0, 1, 3)), ('items', (2, 3, 2, 8))]


def test_empty_aot_entries():
    r"""Spec: Each array-of-tables entry is a table with its own span, from the first `[`
    Spec: A table whose section has no key/value lines spans only its header, ending
    """
    doc = tomlkit.parse('[[e]]\n[[e]]\nx = 1\n')
    assert doc['e'][0].source_span == (1, 0, 1, 5)
    assert doc['e'][1].source_span == (2, 0, 3, 5)
    assert doc['e'].source_span == (1, 0, 3, 5)


def test_nested_aot():
    r"""Spec: Each array-of-tables entry is a table with its own span, from the first `[`
    Spec: The array of tables itself spans from the start of its first entry to the
    """
    src = ('[[a]]\n'
           'n = 1\n'
           '[[a.b]]\n'
           'm = 2\n'
           '[[a.b]]\n'
           '[[a]]\n'
           'n = 3\n')
    doc = tomlkit.parse(src)
    a = doc['a']
    assert a[0].source_span == (1, 0, 2, 5)
    assert a[1].source_span == (6, 0, 7, 5)
    assert a.source_span == (1, 0, 7, 5)
    b = a[0]['b']
    assert b[0].source_span == (3, 0, 4, 5)
    assert b[1].source_span == (5, 0, 5, 7)
    assert b.source_span == (3, 0, 5, 7)


def test_single_entry_aot():
    r"""Spec: The array of tables itself spans from the start of its first entry to the
    """
    doc = tomlkit.parse('[[only]]\nk = "v"\n')
    assert doc['only'].source_span == (1, 0, 2, 7)
    assert doc['only'][0].source_span == (1, 0, 2, 7)


def test_values_inside_tables():
    r"""Spec: Every value has a span, including values inside arrays and inline tables, at
    """
    doc = tomlkit.parse('[t]\n  indented = 3.5\n"q" = true\n')
    assert doc['t']['indented'].source_span == (2, 13, 2, 16)
    assert doc['t'].item('q').source_span == (3, 6, 3, 10)
    assert keys(doc['t']) == [('indented', (2, 2, 2, 10)), ('q', (3, 0, 3, 3))]
