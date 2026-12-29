# Dependency age cutoff

Read before adding or pinning a dependency, action or image. The rules are in
[AGENTS.md](../../AGENTS.md).

`[tool.uv] exclude-newer = "14 days"` makes every uv resolution from a package
index in the project (`uv lock`, `uv add`, the build requirements of `uv build`)
take only artifacts uploaded at least 14 days earlier, and refuse one without an
upload time; `tests/test_dependency_cutoff.py` proves it against a local index.
`uv.lock` records the span, not a date, so it stays valid as time passes.

It covers index packages resolved by uv in this project only. Not covered, so check
the age by hand when pinning:

- direct URL, path or find-links dependencies
- `uvx`, which ignores `[tool.uv]`, so each workflow `uvx` passes `--exclude-newer`
  itself
- the uv binary, GitHub actions, container images, pre-commit hooks

Every GitHub action is pinned by commit SHA under a `# from tag:` comment, which
`tests/test_workflow_pins.py` enforces.

Inputs a pinned action resolves itself (the semantic-release image's base image and
Python packages) are not covered at all.
