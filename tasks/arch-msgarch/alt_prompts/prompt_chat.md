I need a change to the `arch` Python library (volatility models), at commit
`d3e858fc1c99932bb6936cbaf0d1b45b136266e5`. The specification is below; hidden
tests check exactly the behavior it describes.

The relevant modules are attached (paste `arch/univariate/volatility.py`,
`arch/univariate/base.py`, `arch/univariate/mean.py`,
`arch/univariate/distribution.py` and `arch/univariate/__init__.py` from the
source archive below the spec). You may change any module inside the `arch/`
package except `arch/tests/`.

Return the **complete new contents** of every file you change, each in its
own code block headed by its path (for example `arch/univariate/volatility.py`).
Do not return partial snippets or diffs. The existing test suite must still
pass, including its structural checks of public docstrings (numpydoc style).

---

<!-- Paste the full contents of tasks/arch-msgarch/instruction.md here. -->

---

<!-- Paste the source files here. -->
