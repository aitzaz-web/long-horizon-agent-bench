# Alternate-solution prompts for `tomlkit-spans`

These files let you collect independent solutions from other models, to measure
whether the hidden tests accept correct solutions that differ from the reference
(the "independent solutions accepted" row of the validity card).

Give a model **only** the spec. Never share `tests/`, `solution/`,
`validity.toml` or `VALIDITY.md`.

## Files

- `prompt_agent.md`: for a model that can work in a checkout of the repo
  (an agent or IDE assistant). It returns the edited repo or a patch.
- `prompt_chat.md`: for a chat model with no repo access. It includes the
  spec and asks for complete replacement files for the modules it changes.
  The model must know tomlkit's internals well for this to work; expect
  lower quality than the agent prompt.

Both prompts embed `instruction.md` verbatim (copy it in where marked).

## Source to give the model

tomlkit at commit `7bf7284dbd622557d9909f8fee017a4cb169a139`
(`tasks/tomlkit-spans/environment/tomlkit-7bf7284dbd622557d9909f8fee017a4cb169a139.tar.gz`).
The toml-test submodule (`toml-test-08ed869...tar.gz` in the same folder) goes
in `tests/toml-test/`; it is only needed to run the full existing test suite.

## Grading what comes back

Put each solution in its own entry under one directory, as any of:

- a full repo directory,
- a directory holding just `tomlkit/` (the changed package),
- a `.diff`/`.patch` against the pristine commit (any `-p` level).

Then run:

```bash
python3 validity/card.py tasks/tomlkit-spans --solutions path/to/solutions
```

This grades every entry offline with the same verifier and adds the results to
`VALIDITY.md`. A correct solution that fails a hidden test points at a test
that is stricter than the spec (or a spec gap): read its `grade.json`
failures before trusting the task.
