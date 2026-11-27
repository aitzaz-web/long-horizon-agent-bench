# Alternate-solution prompts for `arch-msgarch`

These files let you collect independent solutions from other models, to measure
whether the hidden tests accept correct solutions that differ from the reference
(the "independent solutions accepted" row of the validity card).

Give a model **only** the spec. Never share `tests/`, `solution/`,
`validity.toml`, `VALIDITY.md` or `DECISIONS.md`.

## Files

- `prompt_agent.md`: for a model that can work in a checkout of the repo
  (an agent or IDE assistant). It returns the edited repo or a patch.
- `prompt_chat.md`: for a chat model with no repo access. It includes the
  spec and asks for complete replacement files for the modules it changes.
  arch's modules are large (volatility.py alone is ~5,500 lines), so expect
  this to be hard; the agent prompt is the realistic option.

Both prompts embed `instruction.md` verbatim (copy it in where marked).

## Source to give the model

arch at commit `d3e858fc1c99932bb6936cbaf0d1b45b136266e5`
(`tasks/arch-msgarch/environment/arch-d3e858fc1c99932bb6936cbaf0d1b45b136266e5.tar.gz`).
To build it: `python -m pip install --group dev` and
`SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0 python -m pip install -e . --no-build-isolation`
(the archive has no `.git`, so setuptools-scm needs the version).

## Grading what comes back

Put each solution in its own entry under one directory, as any of:

- a full repo directory,
- a directory holding just `arch/` (the changed package),
- a `.diff`/`.patch` against the pristine commit (any `-p` level).

Then run:

```bash
python3 validity/card.py tasks/arch-msgarch --solutions path/to/solutions
```

This grades every entry offline with the same verifier (including the
7.5-minute original test suite) and adds the results to `VALIDITY.md`. A
correct solution that fails a hidden test points at a test that is stricter
than the spec (or a spec gap): read its `grade.json` failures before trusting
the task.
