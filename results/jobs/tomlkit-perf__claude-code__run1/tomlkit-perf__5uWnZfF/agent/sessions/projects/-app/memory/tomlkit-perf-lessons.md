---
name: tomlkit-perf-lessons
description: "What worked and what backfired when speeding up tomlkit parse/dumps/as_string under the \"results must be byte-identical\" benchmark"
metadata:
  node_type: memory
  type: project
  originSessionId: 9e9e2e83-99dd-409b-b466-e0f11dcc90dd
  modified: +1h39m15.006s
---

Benchmark task: make `tomlkit.parse`/`dumps`/`as_string` fast with byte-identical results (15 workloads: parse/dumps/edit x 5 doc kinds, scored by mean log2 speedup). Final result was ~2.4x geometric mean (parse ~2.4-3.4x, dumps ~2.5-2.8x, edit ~1.7-1.9x).

**Worked:** regex fast paths in the parser that only match well-formed shapes and fall back to the original char-by-char code (so error messages stay identical); exact-type checks (`type(x) is T` / frozenset of leaf types) instead of `isinstance` against ABC-backed classes (Table, AoT, Key, Integer: negative checks cost ~0.2us); bulk construction inside `item()` for runs of plain values; replacing `copy.deepcopy` in out-of-order table validation with a structural copy; dropping `SingleKey._keys = [self]` (a reference cycle per key).

**Backfired:** pausing the GC during parse. It looked like 1.5x in an in-process loop but with the real harness (documents parsed before the timer in the edit workloads) the deferred collection landed in the timed region and made edit workloads up to ~1.7x slower. Reverted.

**Why:** the host is shared and noisy (load average 10-30 at times); only trust measurements taken at low load, using min/median over many runs, and judge changes with the real `/workloads/ops.py bench` harness, not just in-process loops.

**How to apply:** keep a renamed copy of the original package (`tomlkit_orig`) importable side by side and fuzz it against the new code (random docs, mutated docs, out-of-order tables, inline tables, single-line key/values, random edits); verify planted bugs are caught, because some mutants are equivalent and silently pass.
