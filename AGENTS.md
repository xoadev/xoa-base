# AGENTS.md

XOA's shared rules come with XOA's agent plugin, which XOA's people enable for themselves; this
repository only picks their variant (`XOA_RULES` is `oss` in `.claude/settings.json`). Whoever
contributes from outside works without them, with this file, the README and the checks. What this
repository is, how projects use it and how it is tested is in the [README](README.md); what follows
is only what working on it adds.

## This repository

**Stage: published, with callers**: projects call its releases, so what a caller passes or reads
(a workflow's inputs and outputs, an action's, a `.mk` file's variables and targets) only grows,
and a change that breaks it is a major version (`feat!:`), with what each caller must change in its
pull request.

- **Nothing a project calls depends on anything private**: no private repository, secret or
  self-hosted runner; each runner is an input, GitHub's by default. Its own CI runs on acaixa's
  runners (`.acaixa/runners.toml`), and a fork's pull request, which anyone may open, on GitHub's,
  never on acaixa's, with the linters from `.github/actions/linters`.
- **A change to a check comes with the case that proves it**: a Dockerfile in `test/image/accepted`
  or `test/image/rejected`, or a page of the test site, and the cases that must fail fail for that
  reason.
- **What a project needs is added here, never patched in the project**: the project's own part is
  its variables and its content, nothing it takes from this repository.
