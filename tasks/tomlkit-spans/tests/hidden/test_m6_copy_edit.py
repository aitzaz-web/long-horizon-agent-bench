"""Milestone 6: spans through copies and edits."""

import copy
import datetime
import pickle

import tomlkit

SRC = ('title = "t"\n'
       'n = 41\n'
       'f = 1.5\n'
       'arr = [1, 2]\n'
       'it = {k = "v"}\n'
       '[tab]\n'
       'x = 1\n'
       '[[aot]]\n'
       'y = 2\n')


def all_spans(container, prefix=''):
    """Every (path, key span, item span) reachable from a container."""
    out = []
    body = container.body if hasattr(container, 'body') else container.value.body
    for k, v in body:
        if k is None:
            continue
        path = prefix + '/' + k.key
        out.append((path, k.source_span, v.source_span))
        if isinstance(v, (tomlkit.items.Table, tomlkit.items.InlineTable)):
            out += all_spans(v, path)
        elif isinstance(v, tomlkit.items.AoT):
            for i, t in enumerate(v):
                out.append((f'{path}[{i}]', None, t.source_span))
                out += all_spans(t, f'{path}[{i}]')
        elif isinstance(v, tomlkit.items.Array):
            for i, e in enumerate(v):
                out.append((f'{path}[{i}]', None, e.source_span))
    return out


def test_copy_copy_keeps_spans():
    r"""Spec: Copies keep them: `copy.copy()`, `copy.deepcopy()`, a pickle round trip and
    Spec: and keys whose `source_span` equals the original's.
    """
    doc = tomlkit.parse(SRC)
    for name in ('title', 'n', 'f', 'arr', 'it', 'tab', 'aot'):
        item = doc.item(name)
        assert item.source_span is not None
        assert copy.copy(item).source_span == item.source_span, name
    assert copy.copy(doc['arr'][1]).source_span == (4, 10, 4, 11)
    key = doc.body[0][0]
    assert copy.copy(key).source_span == (1, 0, 1, 5)


def test_deepcopy_keeps_every_span():
    r"""Spec: Copies keep them: `copy.copy()`, `copy.deepcopy()`, a pickle round trip and
    Spec: the `.copy()` method of tables, inline tables and documents all produce items
    Spec: and keys whose `source_span` equals the original's.
    """
    doc = tomlkit.parse(SRC)
    expected = all_spans(doc)
    assert all(span is not None for _, _, span in expected)
    assert all_spans(copy.deepcopy(doc)) == expected
    assert copy.deepcopy(doc['aot']).source_span == doc['aot'].source_span
    assert copy.deepcopy(doc['tab'])['x'].source_span == (7, 4, 7, 5)


def test_pickle_round_trip_keeps_spans():
    r"""Spec: Copies keep them: `copy.copy()`, `copy.deepcopy()`, a pickle round trip and
    """
    doc = tomlkit.parse(SRC)
    expected = all_spans(doc)
    assert all_spans(pickle.loads(pickle.dumps(doc))) == expected
    assert pickle.loads(pickle.dumps(doc['n'])).source_span == (2, 4, 2, 6)
    assert pickle.loads(pickle.dumps(doc['it'])).source_span == (5, 5, 5, 14)


def test_copy_methods_keep_spans():
    r"""Spec: the `.copy()` method of tables, inline tables and documents all produce items
    Spec: and keys whose `source_span` equals the original's.
    """
    doc = tomlkit.parse(SRC)
    assert doc['tab'].copy().source_span == (6, 0, 7, 5)
    assert doc['tab'].copy()['x'].source_span == (7, 4, 7, 5)
    assert doc['it'].copy().source_span == (5, 5, 5, 14)
    assert doc['it'].copy()['k'].source_span == (5, 10, 5, 13)
    assert all_spans(doc.copy()) == all_spans(doc)


def test_replacing_a_value_gives_none():
    r"""Spec: New or replacement items get `None`: an item added by an edit, a value
    Spec: assigned to an existing key, and an item produced by arithmetic on a parsed
    """
    doc = tomlkit.parse(SRC)
    doc['title'] = 'replaced'
    doc['tab']['x'] = [1, 2, 3]
    doc['it']['k'] = 'w'
    assert doc['title'].source_span is None
    assert doc['tab']['x'].source_span is None
    assert doc['it']['k'].source_span is None


def test_arithmetic_results_have_no_span():
    r"""Spec: assigned to an existing key, and an item produced by arithmetic on a parsed
    Spec: item (for example `doc["n"] += 1`) all have `source_span` `None`.
    """
    doc = tomlkit.parse(SRC)
    doc['n'] += 1
    assert doc['n'] == 42
    assert doc['n'].source_span is None
    assert (doc['f'] * 2).source_span is None
    assert (doc['title'] + 'x').source_span is None
    d = tomlkit.parse('d = 1979-05-27\n')['d']
    assert d.source_span == (1, 4, 1, 14)
    assert (d + datetime.timedelta(days=1)).source_span is None


def test_new_items_and_keys_have_no_span():
    r"""Spec: New or replacement items get `None`: an item added by an edit, a value
    """
    doc = tomlkit.parse(SRC)
    doc['added'] = 7
    doc['tab']['z'] = 'new'
    doc['arr'].append(3)
    doc['aot'].append({'y': 9})
    assert doc['added'].source_span is None
    assert doc['tab']['z'].source_span is None
    assert doc['arr'][2].source_span is None
    assert doc['aot'][1].source_span is None
    new_keys = [k for k, _ in doc.body if k is not None and k.key == 'added']
    assert new_keys and new_keys[0].source_span is None


def test_spans_never_updated_after_edits():
    r"""Spec: Spans describe the source text and are never updated.
    Spec: Editing a document never changes the span of an item that came from parsing:
    Spec: after adding, removing or changing other items, every parsed item keeps
    Spec: exactly the span it had, even if the text before it moved and even if its own
    Spec: contents changed (for example, an array after `append()`, or a table after a
    Spec: new key is added to it).
    """
    doc = tomlkit.parse(SRC)
    before = dict((p, s) for p, _, s in all_spans(doc))
    doc['title'] = 'a much, much longer title than before'
    del doc['f']
    doc['arr'].append(3)
    doc['tab']['z'] = 'new'
    doc['it']['k2'] = 1
    assert doc['n'].source_span == before['/n']
    assert doc['arr'].source_span == before['/arr'] == (4, 6, 4, 12)
    assert doc['arr'][0].source_span == before['/arr[0]']
    assert doc['it'].source_span == before['/it']
    assert doc['tab'].source_span == before['/tab'] == (6, 0, 7, 5)
    assert doc['tab']['x'].source_span == before['/tab/x']
    assert doc['aot'][0]['y'].source_span == before['/aot[0]/y']
    keys = dict((k.key, k.source_span) for k, _ in doc.body if k is not None)
    assert keys['n'] == (2, 0, 2, 1)
    assert keys['tab'] == (6, 1, 6, 4)


def test_copy_is_independent_of_original_edits():
    r"""Spec: Copies keep them: `copy.copy()`, `copy.deepcopy()`, a pickle round trip and
    Spec: New or replacement items get `None`: an item added by an edit, a value
    """
    doc = tomlkit.parse(SRC)
    clone = copy.deepcopy(doc)
    doc['n'] = 0
    assert doc['n'].source_span is None
    assert clone['n'].source_span == (2, 4, 2, 6)


def test_output_still_byte_identical():
    r"""Spec: Output stays byte-identical to the input: for any document, `as_string()` of
    Spec: the parsed document (and `tomlkit.dumps()` of it) must return exactly the
    Spec: text that was parsed.
    """
    doc = tomlkit.parse(SRC)
    assert doc.as_string() == SRC
    assert tomlkit.dumps(copy.deepcopy(doc)) == SRC
    assert pickle.loads(pickle.dumps(doc)).as_string() == SRC
