"""Milestone 5: tables split across non-adjacent (out-of-order) sections."""

import tomlkit

SPEC_EXAMPLE = '[a]\nx = 1\n[b]\ny = 2\n[a.c]\nz = 3\n'


def body_keys(container):
    body = container.body if hasattr(container, 'body') else container.value.body
    return [(k.key, k.source_span) for k, _ in body if k is not None]


def test_merged_view_has_no_span():
    r"""Spec: Accessing such a table (here `doc["a"]`) returns a merged view; the merged view
    Spec: has `source_span` `None`.
    """
    doc = tomlkit.parse(SPEC_EXAMPLE)
    assert doc['a'].source_span is None


def test_values_inside_merged_view_keep_spans():
    r"""Spec: has `source_span` `None`. Every key and value inside it keeps its own span, and
    Spec: tables reached through it keep theirs (here `doc["a"]["c"]` spans
    Spec: `(5, 0, 6, 5)`).
    """
    doc = tomlkit.parse(SPEC_EXAMPLE)
    a = doc['a']
    assert a['x'].source_span == (2, 4, 2, 5)
    assert a['c'].source_span == (5, 0, 6, 5)
    assert a['c']['z'].source_span == (6, 4, 6, 5)
    assert doc['b'].source_span == (3, 0, 4, 5)


def test_sections_in_body():
    r"""Spec: `(5, 0, 6, 5)`). In `doc.body`, the section headed `[a]` is an ordinary table
    Spec: with its own span `(1, 0, 2, 5)`, and the part created by `[a.c]` is an
    Spec: implicit table.
    """
    doc = tomlkit.parse(SPEC_EXAMPLE)
    sections = [v for k, v in doc.body if k is not None and k.key == 'a']
    assert len(sections) == 2
    assert sections[0].source_span == (1, 0, 2, 5)
    assert sections[1].source_span is None
    assert body_keys(doc) == [('a', (1, 1, 1, 2)), ('b', (3, 1, 3, 2)),
                              ('a', (5, 1, 5, 2))]
    assert body_keys(sections[1]) == [('c', (5, 3, 5, 4))]
    assert body_keys(sections[0]) == [('x', (2, 0, 2, 1))]


def test_explicit_header_after_subtable():
    r"""Spec: A table can be split across non-adjacent sections, for example:
    Spec: has `source_span` `None`. Every key and value inside it keeps its own span, and
    Spec: tables reached through it keep theirs (here `doc["a"]["c"]` spans
    """
    src = '[a.b]\np = 1\n[x]\n[a]\nq = 2\n'
    doc = tomlkit.parse(src)
    assert doc['a'].source_span is None
    assert doc['a']['b'].source_span == (1, 0, 2, 5)
    assert doc['a']['b']['p'].source_span == (2, 4, 2, 5)
    assert doc['a']['q'].source_span == (5, 4, 5, 5)
    assert doc['x'].source_span == (3, 0, 3, 3)
    sections = [v for k, v in doc.body if k is not None and k.key == 'a']
    assert sections[0].source_span is None
    assert sections[1].source_span == (4, 0, 5, 5)


def test_three_sections():
    r"""Spec: Accessing such a table (here `doc["a"]`) returns a merged view; the merged view
    Spec: has `source_span` `None`. Every key and value inside it keeps its own span, and
    """
    src = '[a]\nx = 1\n[b]\n[a.c]\nc = 2\n[d]\n[a.e]\ne = [1, 2]\n'
    doc = tomlkit.parse(src)
    a = doc['a']
    assert a.source_span is None
    assert a['x'].source_span == (2, 4, 2, 5)
    assert a['c'].source_span == (4, 0, 5, 5)
    assert a['e'].source_span == (7, 0, 8, 10)
    assert a['e']['e'][1].source_span == (8, 8, 8, 9)


def test_out_of_order_nested_inside_table():
    r"""Spec: tables reached through it keep theirs (here `doc["a"]["c"]` spans
    Spec: has `source_span` `None`. Every key and value inside it keeps its own span, and
    """
    src = '[t]\n[t.a]\nx = 1\n[t.b]\n[t.a.c]\ny = 2\n'
    doc = tomlkit.parse(src)
    assert doc['t'].source_span == (1, 0, 1, 3)
    assert doc['t']['a'].source_span is None
    assert doc['t']['a']['x'].source_span == (3, 4, 3, 5)
    assert doc['t']['a']['c'].source_span == (5, 0, 6, 5)
    assert doc['t']['b'].source_span == (4, 0, 4, 5)


def test_dotted_key_tables_in_split_table():
    r"""Spec: tables created by dotted keys (like `a` and `b` in `a.b.c = 1`, at any level,
    Spec: has `source_span` `None`. Every key and value inside it keeps its own span, and
    """
    src = '[a]\nd.e = 1\n[b]\n[a.f]\ng = 2\n'
    doc = tomlkit.parse(src)
    assert doc['a'].source_span is None
    assert doc['a']['d'].source_span is None
    assert doc['a']['d']['e'].source_span == (2, 6, 2, 7)
    assert doc['a']['f']['g'].source_span == (5, 4, 5, 5)


def test_round_trip_out_of_order():
    r"""Spec: Output stays byte-identical to the input: for any document, `as_string()` of
    """
    src = '[a]\nx = 1 # c\n\n[b]\ny = 2\n\n[a.c]\nz = 3\n'
    assert tomlkit.parse(src).as_string() == src
