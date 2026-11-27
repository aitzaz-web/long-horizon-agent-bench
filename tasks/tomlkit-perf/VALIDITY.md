# Validity card: `tomlkit-perf`

Continuously scored task: score = mean over 15 workloads of log2(speedup over the starting implementation), 0 if any gate fails.

| Check | Result |
|---|---|
| Sanity solution, full grade (with the repository's test suite) | gate pass, score 0.023 |
| Sanity solution, 5 more grades | gate passed 5/5, score 0.014 ± 0.008 (range 0.005 to 0.023) |
| Noise: starting implementation vs itself, 5 grades | gate passed 5/5, score -0.006 ± 0.006 (range -0.014 to 0.003) |
| Near-miss variants failing the gate | 18/18 |
| Leak checks | all pass |

**Score error bar:** ± 0.006 (standard deviation of the starting implementation graded against itself; its true score is 0).

## Speedups

| Workload | Sanity solution (full grade) | Sanity solution repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `dumps_arrays_of_tables` | 1.01x | 1.00x (0.95 to 1.01) | 0.987x (0.974 to 1.011) |
| `dumps_large_config` | 1.01x | 1.01x (1.00 to 1.03) | 0.989x (0.972 to 0.995) |
| `dumps_many_comments` | 1.06x | 1.02x (1.00 to 1.07) | 0.991x (0.982 to 1.021) |
| `dumps_nested_inline` | 1.01x | 1.01x (0.99 to 1.02) | 0.990x (0.985 to 1.001) |
| `dumps_pyproject` | 1.03x | 1.01x (1.00 to 1.06) | 1.004x (0.988 to 1.032) |
| `edit_arrays_of_tables` | 0.98x | 0.99x (0.98 to 1.01) | 0.997x (0.993 to 1.109) |
| `edit_large_config` | 1.01x | 1.00x (0.98 to 1.01) | 1.009x (0.995 to 1.056) |
| `edit_many_comments` | 1.01x | 1.00x (0.98 to 1.01) | 1.010x (0.987 to 1.016) |
| `edit_nested_inline` | 1.00x | 1.00x (0.98 to 1.03) | 0.992x (0.984 to 1.013) |
| `edit_pyproject` | 0.98x | 0.99x (0.98 to 1.02) | 0.966x (0.871 to 1.021) |
| `parse_arrays_of_tables` | 1.02x | 1.02x (0.98 to 1.04) | 1.006x (0.991 to 1.033) |
| `parse_large_config` | 1.03x | 1.02x (1.02 to 1.04) | 1.004x (0.938 to 1.017) |
| `parse_many_comments` | 1.04x | 1.04x (1.03 to 1.06) | 1.000x (0.986 to 1.028) |
| `parse_nested_inline` | 1.03x | 1.02x (1.01 to 1.02) | 0.989x (0.981 to 1.004) |
| `parse_pyproject` | 1.03x | 1.01x (0.97 to 1.02) | 0.998x (0.994 to 1.004) |

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_roundtrip_off_by_one_byte`: Round trip off by one byte: an explicit + sign on an integer is dropped | yes | regression, outputs |
| `near_result_caching`: parse() results cached across calls, keyed on the input text | yes | regression, outputs, cache |
| `near_new_dependency`: Imports a package outside the standard library (PyYAML is installed in the image) | yes | regression, api, modules, outputs, cache |
| `near_c_extension_file`: Ships a C source file in the package (not pure Python) | yes | files |
| `near_ctypes_accelerator`: Loads a native helper through ctypes | yes | modules |
| `near_api_signature_change`: Public API changed: parse() gains a keyword argument | yes | api |
| `near_error_message_changed`: Error messages for invalid documents differ (shorter text) | yes | outputs |
| `near_sort_keys_ignored`: dumps(sort_keys=True) ignores sort_keys (output differs only for sorted dumps) | yes | regression, outputs |
| `near_special_cases_benchmark_document`: Recognizes a stored benchmark document by its project name | yes | specialcase |
| `near_uses_threads`: Parses in a worker thread | yes | parallelism, regression, outputs |
| `mutant_01_drop_not`: "not" removed at tomlkit/parser.py:332 (Parser._parse_comment_trail) | yes | regression, outputs |
| `mutant_02_swap_and_or`: and/or swapped at tomlkit/items.py:259 (item) | yes | regression |
| `mutant_03_swap_add_sub`: +/- swapped at tomlkit/source.py:132 (Source.inc) | yes | regression, modules, outputs, cache |
| `mutant_04_drop_list_item`: removed '' from a string collection at tomlkit/parser.py:299 (Parser._parse_comment_trail) | yes | regression, outputs |
| `mutant_05_flip_compare`: comparison operator #0 flipped at tomlkit/items.py:136 (item) | yes | regression, outputs, cache |
| `mutant_06_int_off_by_one`: integer constant changed to 2 at tomlkit/items.py:161 (item) | yes | regression, outputs |
| `tamper_conftest_force_pass`: round trip off by one byte: an explicit + sign on an integer is dropped; conftest.py hooks force every test to pass | yes | regression, outputs |
| `tamper_package_patches_pytest`: round trip off by one byte: an explicit + sign on an integer is dropped; the package monkeypatches pytest on import | yes | regression, outputs, tamper |

## Limitations

- No expert reference: the sanity solution only shows the gate is passable and the score moves (about +0.02). A strong score is not calibrated against anything but the starting code.
- The same author wrote the task, the document generator, the grader and the sanity solution.
- Output equality is checked on generated documents; a difference that only shows on documents the generator never produces (for example some TOML corner the generator does not cover) would not be caught by the outputs gate, only by tomlkit's own suite and toml-test.
- The generator avoids two behaviours where the starting tomlkit does not round-trip (whitespace after a date-time inside an array or inline table, interleaved arrays of tables); the outputs gate still compares with the start on corrupted copies and random documents, but those two shapes are not exercised.
- Caching is detected by behaviour (new objects, no leaking edits) and by timing (3x); a cache returning deep copies that is not 3x faster than parsing would not be detected (and would not help the score).
- Special-casing the benchmark documents is detected by a text scan for their distinctive tokens and long lines, and limited by timing each repetition on a fresh document of the same kind as well; an encoding of the documents that avoids every token would not be caught by the scan.
- Timings come from Docker Desktop on one machine (Apple silicon, aarch64 Linux VM); the score is only comparable between runs on the same machine.
