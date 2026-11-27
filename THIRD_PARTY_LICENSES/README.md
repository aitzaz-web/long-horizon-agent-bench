# Third-party code in this repository

Each task starts from a pinned commit of an open-source project. The pinned
source is stored unmodified as a tarball (`tasks/<task>/environment/*.tar.gz`,
and a copy in `tasks/<task>/tests/`), which includes the project's own license
file. Modified or extracted copies of those projects also appear in:

- `tasks/<task>/solution/` (reference or sanity solutions),
- `tasks/<task>/tests/` (grader copies, e.g. the renamed sqlparse used by
  task6's rewrite gate, and generated mutants),
- `results/jobs/<job>/<trial>/artifacts/app/` (each agent's saved repository),
- `taskN/*/final.diff` and `results/diffs/` (diffs against the pinned source).

Those copies remain under the upstream licenses reproduced here:

| Project | Pinned commit | License file | Used by |
|---|---|---|---|
| [arch](https://github.com/bashtage/arch) | `d3e858fc1c99` | [arch/LICENSE.md](arch/LICENSE.md) | task1, task2, task4 (task4's price series come from `arch.data`) |
| [tomlkit](https://github.com/python-poetry/tomlkit) | `7bf7284dbd62` | [tomlkit/LICENSE](tomlkit/LICENSE) | task3, tomlkit-spans |
| [toml-test](https://github.com/toml-lang/toml-test) | `08ed86978645` | [toml-test/LICENSE](toml-test/LICENSE) | task3, tomlkit-spans (conformance data) |
| [APScheduler](https://github.com/agronholm/apscheduler) | `a37e6c970419` | [apscheduler/LICENSE.txt](apscheduler/LICENSE.txt) | task5 |
| [sqlparse](https://github.com/andialbrecht/sqlparse) | `09dbe1eec31e` | [sqlparse/LICENSE](sqlparse/LICENSE) | task6, sqlparse-lint |
| [mpmath](https://github.com/mpmath/mpmath) | `0738cf59a3ff` | [mpmath/LICENSE](mpmath/LICENSE) | task7 |

The upstream sqlparse repository ships `CLAUDE.md` and `AGENTS.md`, and
tomlkit ships `AGENTS.md`. These are the projects' own contributor notes, which
the agents saw as part of the starting repository. They remain inside the
unmodified tarballs (so the pinned checksums still match) but were removed from
the extracted copies published here.
