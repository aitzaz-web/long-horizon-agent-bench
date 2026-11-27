I need a change to the `tomlkit` Python library (style-preserving TOML parser),
at commit `7bf7284dbd622557d9909f8fee017a4cb169a139`. The specification is
below; hidden tests check exactly the behavior it describes.

The relevant modules are attached (paste `tomlkit/parser.py`,
`tomlkit/source.py`, `tomlkit/items.py`, `tomlkit/container.py`,
`tomlkit/api.py` from the source archive below the spec). You may change any
module inside the `tomlkit/` package.

Return the **complete new contents** of every file you change, each in its
own code block headed by its path (for example `tomlkit/parser.py`). Do not
return partial snippets or diffs. Do not change behavior beyond what the
specification requires: the existing test suite must still pass, and output
must stay byte-identical to the input.

---

<!-- Paste the full contents of tasks/tomlkit-spans/instruction.md here. -->

---

<!-- Paste the source files here. -->
