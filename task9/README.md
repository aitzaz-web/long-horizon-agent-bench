# task9: tick-compress: compress market tick data losslessly

**Status: specified only, not built.** No environment, grader, sanity solution
or validity card yet. **Pending results: no agent runs yet.**

## Task

Starting state: a small purpose-written Python package with a working
baseline compressor (a straightforward fixed-width binary encoding, then zlib)
and a fixed interface:

```python
compress(ticks) -> bytes
decompress(data: bytes) -> ticks
```

Ticks are synthetic trades and quotes: timestamp, price, size, side. They come
from a realistic generator with clustered arrivals, prices on a tick grid
with mean-reverting spreads, round-lot sizes and bursts. The agent sees sample
files only, never the generator. Hidden test files come from the same
generator with different seeds.

This is the one task in the benchmark not built on an existing open-source
repository (see [DECISIONS.md](DECISIONS.md)).

## Scoring (continuous)

Score = mean over hidden files of log2(baseline compressed size / agent's
compressed size). 0 = same as the baseline, 1 = half the size. 0 if any gate
fails.

## Gate (deterministic correctness only)

- Exact round trip on every hidden file (`decompress(compress(t)) == t`,
  field by field, bit-exact floats).
- `compress` and `decompress` each no more than 3x slower than the baseline.
- Standard library and numpy only.
- No data embedded in the code beyond a stated size limit (for example
  64 KB of source and constants), so the generator's parameters or sample
  data cannot be smuggled in as a dictionary.
- Deterministic output (the same input gives the same bytes).

## Validity card (planned)

- nop and sanity solution (for example, delta-encode timestamps and prices
  before zlib).
- Near-misses that must fail the gate:
  - a lossy round trip (rounded prices)
  - embedded lookup tables or a zlib dictionary over the size limit
  - too slow
  - non-deterministic output
- Leak checks: the generator and hidden files must not be in the agent image.
- Score noise from grading the starting state 5 times (deterministic, so the
  error bar is 0; the timing gate's spread is reported).

## To build

Write the generator (host and grader only), the sample files, the baseline
package, the grader and the sanity solution, then run the validity checks
above. Agent runs: Claude Code, Codex and Gemini (Terminus 2), not scheduled.

## Results

Pending results: no agent runs yet.
