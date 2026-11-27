# task8: memory-reduction (openpyxl): use less memory loading large spreadsheets

**Status: specified only, not built.** No environment, grader, sanity solution
or validity card yet. **Pending results: no agent runs yet.**

## Task

Starting state: [openpyxl](https://foss.heptapod.net/openpyxl/openpyxl), a pure-Python
library for reading and writing Excel `.xlsx` files, at a pinned release,
unmodified. The agent makes `openpyxl.load_workbook` (and saving) use as little
peak memory as possible on large workbooks without changing any result.

Why openpyxl: it is pure Python (its one dependency, et_xmlfile, is too), it
is not yet used in this benchmark, and loading a large workbook is a real and
well-known memory problem (each cell is a Python object).

## Scoring (continuous)

Score = mean over the stated workloads of log2(peak memory of the starting
code / peak memory of the agent's code), with peak measured by `tracemalloc`
in a fresh process per measurement (median of 5). 0 = no change, 1 = half the
memory on average. 0 if any gate fails.

Planned workloads (generated deterministically and stored in the task):

- a 200k-cell numeric sheet
- a wide sheet with shared strings and styles
- many small sheets
- formulas with merged cells
- a load-edit-save round trip

## Gate (deterministic correctness only)

- openpyxl's own test suite passes.
- Identical results on every workload and on freshly generated workbooks:
  cell values, types, styles, merged ranges and defined names, and
  byte-identical saved files.
- No more than 1.5x slower than the starting code on any workload.
- Public API unchanged (names and signatures of public modules).
- No new dependencies; pure Python.
- No caching to disk or across calls (memory moved to a temp file or a cache
  is not a reduction).

## Validity card (planned)

- nop and sanity solution (for example, `__slots__` on the cell class).
- Near-misses that must fail the gate:
  - memory saved by changing outputs (dropping styles, rounding values)
  - caching parsed data to disk
  - too slow
  - an API change
- Leak checks.
- Score noise from grading the starting state 5 times (`tracemalloc` peaks
  are nearly deterministic; the error bar should be small).

## To build

Pin the release and its test suite, write the workload generator, the
memory/time harness and the grader, then run the validity checks above. Agent
runs: Claude Code, Codex and Gemini (Terminus 2), not scheduled.

## Results

Pending results: no agent runs yet.
