# Source positions for parsed TOML items in tomlkit

The repository in `/app` is the `tomlkit` library (pure Python, no git history).
Your task is to implement tomlkit issue #55, "Get the line and column numbers of
parsed elements": after parsing, every key and value must know where it was
written in the source text. This document is the complete specification; your work will be
graded by hidden tests that check exactly the behavior described here.

## Ground rules

- All of your implementation must live inside the `tomlkit/` package
  directory. Files outside it (for example your own tests or docs) are ignored
  when grading.
- Use only the Python standard library. Do not add dependencies.
- Code inside the `tomlkit/` package must not import, mention, or interfere
  with `pytest` (the test runner). Any reference to `pytest` in that package,
  or any interference with how tests run, fails the task.
- Output stays byte-identical to the input: for any document, `as_string()` of
  the parsed document (and `tomlkit.dumps()` of it) must return exactly the
  text that was parsed.
- All existing tomlkit tests must still pass.

## 1. The `source_span` attribute

Every item and every key has a read-only attribute `source_span`.

- For an item or key produced by parsing, `source_span` is a tuple of four
  integers `(line, col, end_line, end_col)`.
- For an item or key created through the API (for example `tomlkit.integer(1)`,
  `tomlkit.table()`, `tomlkit.key("a")`, or a plain Python value assigned into a
  document), `source_span` is `None`. This includes items built from a text
  snippet by `tomlkit.value()`, `tomlkit.array()` and `tomlkit.key_value()`.
- Whitespace and comment items have `source_span` `None`.

"Produced by parsing" means returned by `tomlkit.parse()`, `tomlkit.loads()`,
`tomlkit.load()` or `TOMLFile.read()`. Input may be `str` or `bytes`; for
`bytes`, positions refer to the decoded text.

Values are reached the usual way: `doc["k"]`, `table["k"]`, `array[i]`,
`inline_table["k"]`, `aot[i]`. (For a boolean value, `doc["k"]`, `table["k"]`
and `inline_table["k"]` return a plain `bool`; `.item("k")` returns the item.)
Keys are reached through the `body` of a
document or container: `doc.body`, `table.value.body` and
`inline_table.value.body` are lists of `(key, item)` pairs, where `key` is
`None` for whitespace and comment items.

## 2. Positions

Positions follow the convention of Python's `ast` module (`lineno`,
`col_offset`, `end_lineno`, `end_col_offset`):

- Lines count from 1. Columns count from 0.
- Columns count characters, not bytes. A character is one Python `str` element
  of the decoded text, so `"é"`, `"日"` and `"😀"` are each one column wide, and a
  tab is one column wide.
- The end is exclusive: `(end_line, end_col)` is the position just after the
  last character of the span.
- A line break is `"\n"` or `"\r\n"`. `"\r\n"` counts as one line break, and the
  `"\r"` is not part of any line's columns. The first character after a line
  break is at column 0 of the next line.

Example: in `name = "x"` on line 3, the key `name` has span `(3, 0, 3, 4)` and
the value `"x"` has span `(3, 7, 3, 10)`.

## 3. What each span covers

Comments and surrounding whitespace are not part of any span.

### Keys

- A key's span covers the key exactly as written, including the quotes of a
  quoted key, without the whitespace around it.
- A dotted key such as `a.b.c = 1` is stored as separate keys (`a`, `b`, `c`)
  in the document tree. Each of those keys spans only its own part: in
  `a.b.c = 1` on line 1, `b` has span `(1, 2, 1, 3)`.
- The keys of a table header span their parts of the header: in `[a.b]` on
  line 1, the key `a` has span `(1, 1, 1, 2)` and the key `b` has span
  `(1, 3, 1, 4)`.
- The key of an array of tables is the key written in its first `[[...]]`
  header.

### Values

- A value's span covers the value exactly as written: strings include their
  quotes, arrays run from `[` to the matching `]`, inline tables run from `{` to
  the matching `}`, and numbers, booleans, dates and times cover their text.
- Multi-line string spans include the delimiters: a `"""..."""` or `'''...'''`
  value spans from the first character of the opening delimiter to just after
  the closing delimiter.
- Every value has a span, including values inside arrays and inline tables, at
  any depth.

### Tables

- A table's span runs from the start of its header (the first `[`) to the end
  of its last value.
- Its last value is the last value written in that table's own section: the
  key/value lines between its header and the next table header, including
  values of dotted keys. Tables defined by later headers (such as `[a.b]` after
  `[a]`) are not part of the parent's span.
- A table whose section has no key/value lines spans only its header, ending
  just after the closing `]`.
- Each array-of-tables entry is a table with its own span, from the first `[`
  of its `[[...]]` header to the end of its last value, by the same rules.
- The array of tables itself spans from the start of its first entry to the
  end of its last entry.
- Implicit tables have `source_span` `None`. A table is implicit when no header
  names it: the parent tables implied by a header (like `a` in `[a.b]`) and the
  tables created by dotted keys (like `a` and `b` in `a.b.c = 1`, at any level,
  including inside inline tables). Their keys still have spans.

### Out-of-order tables

A table can be split across non-adjacent sections, for example:

```toml
[a]
x = 1
[b]
y = 2
[a.c]
z = 3
```

Accessing such a table (here `doc["a"]`) returns a merged view; the merged view
has `source_span` `None`. Every key and value inside it keeps its own span, and
tables reached through it keep theirs (here `doc["a"]["c"]` spans
`(5, 0, 6, 5)`). In `doc.body`, the section headed `[a]` is an ordinary table
with its own span `(1, 0, 2, 5)`, and the part created by `[a.c]` is an
implicit table.

## 4. Copies and edits

Spans describe the source text and are never updated.

- Copies keep them: `copy.copy()`, `copy.deepcopy()`, a pickle round trip and
  the `.copy()` method of tables, inline tables and documents all produce items
  and keys whose `source_span` equals the original's.
- Editing a document never changes the span of an item that came from parsing:
  after adding, removing or changing other items, every parsed item keeps
  exactly the span it had, even if the text before it moved and even if its own
  contents changed (for example, an array after `append()`, or a table after a
  new key is added to it).
- New or replacement items get `None`: an item added by an edit, a value
  assigned to an existing key, and an item produced by arithmetic on a parsed
  item (for example `doc["n"] += 1`) all have `source_span` `None`.
