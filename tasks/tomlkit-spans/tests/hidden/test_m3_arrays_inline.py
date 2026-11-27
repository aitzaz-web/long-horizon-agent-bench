"""Milestone 3: arrays and inline tables, including nested."""

import tomlkit


def keys(item):
    return [(k.key, k.source_span) for k, _ in item.value.body if k is not None]


def test_array_and_elements():
    r"""Spec: A value's span covers the value exactly as written: strings include their
    Spec: quotes, arrays run from `[` to the matching `]`, inline tables run from `{` to
    Spec: Every value has a span, including values inside arrays and inline tables, at
    """
    doc = tomlkit.parse('arr = [1, "two", 3.0]\n')
    arr = doc['arr']
    assert arr.source_span == (1, 6, 1, 21)
    assert [v.source_span for v in arr] == [(1, 7, 1, 8), (1, 10, 1, 15),
                                            (1, 17, 1, 20)]


def test_array_element_access_by_index():
    r"""Spec: Values are reached the usual way: `doc["k"]`, `table["k"]`, `array[i]`,
    """
    doc = tomlkit.parse('flags = [true, false]\n')
    assert doc['flags'][0].source_span == (1, 9, 1, 13)
    assert doc['flags'][1].source_span == (1, 15, 1, 20)


def test_multiline_array_with_comments_and_trailing_comma():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    Spec: Every value has a span, including values inside arrays and inline tables, at
    Spec: any depth.
    """
    src = ('m = [   # open\n'
           '  1,    # one\n'
           '  # standalone\n'
           '  [2, 3],\n'
           ']\n')
    doc = tomlkit.parse(src)
    m = doc['m']
    assert m.source_span == (1, 4, 5, 1)
    assert m[0].source_span == (2, 2, 2, 3)
    assert m[1].source_span == (4, 2, 4, 8)
    assert m[1][0].source_span == (4, 3, 4, 4)
    assert m[1][1].source_span == (4, 6, 4, 7)


def test_empty_array_and_inline_table():
    r"""Spec: quotes, arrays run from `[` to the matching `]`, inline tables run from `{` to
    Spec: the matching `}`, and numbers, booleans, dates and times cover their text.
    """
    doc = tomlkit.parse('e = []\nf = {}\ng = [ ]\n')
    assert doc['e'].source_span == (1, 4, 1, 6)
    assert doc['f'].source_span == (2, 4, 2, 6)
    assert doc['g'].source_span == (3, 4, 3, 7)


def test_inline_table_keys_and_values():
    r"""Spec: `inline_table.value.body` are lists of `(key, item)` pairs, where `key` is
    Spec: the matching `}`, and numbers, booleans, dates and times cover their text.
    """
    doc = tomlkit.parse('p = { x = 1, y = "s" }\n')
    p = doc['p']
    assert p.source_span == (1, 4, 1, 22)
    assert keys(p) == [('x', (1, 6, 1, 7)), ('y', (1, 13, 1, 14))]
    assert p['x'].source_span == (1, 10, 1, 11)
    assert p['y'].source_span == (1, 17, 1, 20)


def test_inline_table_boolean_via_item():
    r"""Spec: and `inline_table["k"]` return a plain `bool`; `.item("k")` returns the item.)
    """
    doc = tomlkit.parse('t = {b = false}\n')
    assert doc['t'].item('b').source_span == (1, 9, 1, 14)


def test_deeply_nested_values():
    r"""Spec: Every value has a span, including values inside arrays and inline tables, at
    Spec: any depth.
    """
    doc = tomlkit.parse('n = {a = {b = [1, {c = 2}]}}\n')
    n = doc['n']
    assert n.source_span == (1, 4, 1, 28)
    assert n['a'].source_span == (1, 9, 1, 27)
    b = n['a']['b']
    assert b.source_span == (1, 14, 1, 26)
    assert b[0].source_span == (1, 15, 1, 16)
    assert b[1].source_span == (1, 18, 1, 25)
    assert keys(b[1]) == [('c', (1, 19, 1, 20))]
    assert b[1]['c'].source_span == (1, 23, 1, 24)
    assert keys(n) == [('a', (1, 5, 1, 6))]
    assert keys(n['a']) == [('b', (1, 10, 1, 11))]


def test_array_of_inline_tables_multiline():
    r"""Spec: Every value has a span, including values inside arrays and inline tables, at
    """
    src = 'pts = [\n  { x = 1 },\n  { x = 2 },\n]\n'
    doc = tomlkit.parse(src)
    pts = doc['pts']
    assert pts.source_span == (1, 6, 4, 1)
    assert pts[0].source_span == (2, 2, 2, 11)
    assert pts[0]['x'].source_span == (2, 8, 2, 9)
    assert pts[1].source_span == (3, 2, 3, 11)
    assert keys(pts[1]) == [('x', (3, 4, 3, 5))]


def test_dotted_keys_inside_inline_table():
    r"""Spec: tables created by dotted keys (like `a` and `b` in `a.b.c = 1`, at any level,
    Spec: including inside inline tables). Their keys still have spans.
    """
    doc = tomlkit.parse('t = {a.b = 1, c = 2}\n')
    t = doc['t']
    assert t.source_span == (1, 4, 1, 20)
    assert t['a'].source_span is None
    assert keys(t) == [('a', (1, 5, 1, 6)), ('c', (1, 14, 1, 15))]
    assert keys(t['a']) == [('b', (1, 7, 1, 8))]
    assert t['a']['b'].source_span == (1, 11, 1, 12)
    assert t['c'].source_span == (1, 18, 1, 19)


def test_multiline_inline_table():
    r"""Spec: Comments and surrounding whitespace are not part of any span.
    Spec: the matching `}`, and numbers, booleans, dates and times cover their text.
    """
    src = 'cfg = {\n  a = 1,   # c\n  b = [2],\n}\n'
    doc = tomlkit.parse(src)
    cfg = doc['cfg']
    assert cfg.source_span == (1, 6, 4, 1)
    assert keys(cfg) == [('a', (2, 2, 2, 3)), ('b', (3, 2, 3, 3))]
    assert cfg['a'].source_span == (2, 6, 2, 7)
    assert cfg['b'].source_span == (3, 6, 3, 9)
    assert cfg['b'][0].source_span == (3, 7, 3, 8)


def test_inline_table_as_last_value_of_table():
    r"""Spec: A table's span runs from the start of its header (the first `[`) to the end
    Spec: of its last value.
    """
    doc = tomlkit.parse('[t]\nit = { k = "v" }  # c\n')
    assert doc['t'].source_span == (1, 0, 2, 16)
    assert doc['t']['it']['k'].source_span == (2, 11, 2, 14)


def test_nested_arrays_across_lines():
    r"""Spec: any depth.
    """
    src = 'grid = [\n  [1, 2],\n  [\n    3,\n  ],\n]\n'
    doc = tomlkit.parse(src)
    g = doc['grid']
    assert g.source_span == (1, 7, 6, 1)
    assert g[0].source_span == (2, 2, 2, 8)
    assert g[1].source_span == (3, 2, 5, 3)
    assert g[1][0].source_span == (4, 4, 4, 5)


def test_dates_and_strings_inside_arrays():
    r"""Spec: Every value has a span, including values inside arrays and inline tables, at
    """
    doc = tomlkit.parse("d = [1979-05-27, 'lit', 07:32:00]\n")
    assert [v.source_span for v in doc['d']] == [(1, 5, 1, 15), (1, 17, 1, 22),
                                                (1, 24, 1, 32)]
