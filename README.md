# xoa-base

The checks and workflows shared by XOA Desarrollo's projects, for anyone to use: they need no
credentials.

| Folder       | For                                                                       |
| ------------ | ------------------------------------------------------------------------- |
| `website/`   | A static Lume site; what it checks, in `website/mod.ts` and `a11y.ts`     |
| `container/` | A container image; what it checks, in `container/image.mk` and `image.sh` |
| `infra/`     | A project's infrastructure in OpenTofu; its targets, in `infra/infra.mk`  |
| `lint/`      | The linters any repository may need, one `.mk` each                       |
| `base.mk`    | What every Makefile shares: bash with pipefail and `make help`            |

## Using it in a project

A project names one release of this repository, by its commit, and never edits what it takes from
it: a change goes here, and the project moves to the release that brings it.

**The CI names the commit**, in the `uses:` lines of the workflows that call this repository's
workflows or actions, with its version beside it, which Dependabot's `github-actions` ecosystem
moves, with the same week's cooldown as everything else. For an image,
`.github/workflows/image.yml`:

```yaml
name: image
on:
  pull_request:
    paths: [Dockerfile, Makefile, src/**, .github/workflows/image.yml]
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  image:
    uses: xoadev/xoa-base/.github/workflows/image.yml@<sha> # vX.Y.Z
```

**The `Makefile` reads that commit** from the workflows, fetches this repository at it into
`.xoa-base/`, which the project's `.gitignore` lists, and includes `base.mk` first and then the
areas it uses:

<!-- fetch -->

```make
# xoadev/xoa-base at the commit the project's workflows call, which Dependabot moves: make reads it
# from them, fetches it into .xoa-base/ when it is missing or at another commit, and git checks it.
XOA_BASE := $(sort $(shell sed -n 's|.*xoadev/xoa-base/\.github/[^@]*@\([0-9a-f]\{40\}\).*|\1|p' .github/workflows/*.y*ml))
$(if $(XOA_BASE),,$(error no workflow calls xoa-base yet: add the one its README shows first))
$(if $(filter 1,$(words $(XOA_BASE))),,$(error the workflows call xoa-base at $(XOA_BASE): one commit, in every uses: line))
include .xoa-base/$(XOA_BASE)/base.mk
include .xoa-base/$(XOA_BASE)/container/image.mk
.xoa-base/$(XOA_BASE)/%: .xoa-base/$(XOA_BASE)/.fetched ;
.xoa-base/$(XOA_BASE)/.fetched:
	@rm -rf .xoa-base && git init -q $(@D)
	@git -C $(@D) fetch -q --depth 1 https://github.com/xoadev/xoa-base $(XOA_BASE)
	@git -C $(@D) checkout -q FETCH_HEAD && touch $@
```

**`container/`**: above the `include`, the project sets the variables `image.mk` lists and wires its
targets into its own:

```make
IMAGE := myapp:local
# What a real request does, inside the image, under a deployment's restrictions ($$IMAGE_RUN).
IMAGE_CHECK = $$IMAGE_RUN "$$IMAGE" check /data
lint: image-lint
test: image-check
```

Its arm64 check starts the image under QEMU, which `image.yml` registers for the job. A runner
whose host registers it already passes `qemu: false`: registering it again from inside a rootless
engine hides the host's (`binfmt_misc` is per user namespace), and arm64 images stop starting.

An image compiled in stages that cannot cross-compile builds each architecture on its own runner
rather than under emulation: two jobs, one with `platforms: linux/arm64` and
`runner: '"ubuntu-24.04-arm"'`.

**`lint/`**: the project includes the linters it needs the same way
(`include .xoa-base/$(XOA_BASE)/lint/markdown.mk`, and so on) and puts their targets in its `lint`.
Each says in its first lines what it checks and how. The tools come with the machine, never with
`make`: on acaixa's runners from acaixa's catalog, on GitHub's from
`uses: xoadev/xoa-base/.github/actions/linters@<sha>` after `actions/setup-go`, and anywhere else
they are installed by hand; a `.mk` fails saying which one is missing or too old. `editorconfig.mk`
checks the project's own `.editorconfig`, which `shell.mk`'s shfmt also follows. `acaixa.mk` checks
a project's `.acaixa/runners.toml` with the acaixa of acaixa's runners, which GitHub's lack: a job
there runs `make lint ACAIXA_RUNNERS=`. It proves that each credential's signature holds for its
fields and the repository, not that its signer is one of the secret's `authorizers`, which only the
central gateway knows; a sealed credential, which only the central gateway opens, is checked for
its prefix alone.

**`website/`** is a Lume plugin the site imports by the same commit, and `website/web.mk` its
targets, included like the others: how, and the format of the site's prose it reads, in
[`website/README.md`](website/README.md).

**`infra/`**: a project whose cloud is declared in OpenTofu includes `infra/infra.mk` and calls
`.github/workflows/infra.yml` from its own workflow, as that file's first lines show: every change
is linted and its provider lock checked without credentials, `apply` runs on demand and `check` on a
schedule, and a plan that destroys or replaces anything stops for a person
(`make infra-apply ALLOW_DESTROY=1`). Its configuration's `versions.tf` takes OpenTofu with a
constraint, `required_version = "~> X.Y"`, the one place it is written: acaixa's runners bring the
catalog's OpenTofu, which moves to each new release, and GitHub's install the newest release of the
constraint's first version (1.13.x for `~> 1.13`). Only taking the cloud's identity is particular to
a provider: one input per provider, Google Cloud's today. `apply` and `check` leave the plan in the
run's summary, in a code block cut at GitHub's limit, with sensitive values masked as OpenTofu
prints them.

**Releases**: `release-draft.yml`, on every push to `main`, rewrites the draft of the next version
that convco reads in the Conventional Commits, and `release.yml`, from a `workflow_dispatch`,
publishes it, alone or with what the project's make target builds: its first lines are the contract.
With `commit: ${{ github.sha }}` it publishes only the commit it was launched on, and fails before
building when the draft is at another one: wait for `release-draft`, or run it again if it failed or
was cancelled, and launch the release again. When a release fails after its `what` job, run its
failed jobs again; when it fails in `what` or before, all of them. An artifact signed with a key of
the project's (an APK's keystore) names the GitHub environment that holds it, `environment`, which
only `main` should take: the build reads its secrets as files.
A project that releases several things calls both with a `tag-prefix` each.

**Runners**: every job runs on GitHub's `ubuntu-latest` unless the project names its own, as JSON
(a label, or a list of labels, such as `'["xoa-1g-1cpu"]'`), in the workflow's `runner` input;
`release.yml` takes a second one, `build-runner`, for its build and for publishing an image. A
runner of the project's brings what the job uses and the workflow does not install: Docker with
buildx for an image, the project's toolchain for a build, Python for the infrastructure. A public
repository's pull requests come from anyone, so a fork's takes GitHub's runners, as this
repository's `check.yml` does.

**An agent**: `agent.yml` runs a project's agent as a job on a labelled issue, on a runner of the
project's own (`runs-on`, the one required input: a label of acaixa's template with the profile of
the agent's job). It is only glue: it trusts the gateway, checks out the project, takes the agent's
repository (`agent-repo` and `agent-ref`, xoa-obradoiro's `main` unless the caller says another) and
runs its script, which routes the event to an issue, prepares the session and talks with the issue's
people until it has been idle or has run too long, when it is saved as an artifact for the next
event. The credentials are the project's, sealed in its `.acaixa/runners.toml` for the placeholders
the workflow holds, which are worth nothing elsewhere; it takes only `issues: labeled` and
`workflow_dispatch`, the triggers whose runs get a credential sealed for `main`. Whoever can push to
the agent's `main` changes every project's agent at once. Its first lines are the contract.

## Development

`make help` lists the targets and what each checks; CI runs `make check` across its jobs, plus
`fetch-test` and `image-test`. Beyond Deno, `make infra-summary-test` needs OpenTofu,
`make image-test` needs Docker with buildx and QEMU, and `make fetch-test` needs this commit on
GitHub (`XOA_BASE_TEST=<sha>` for another). `acaixa-lint` and `acaixa-test` need acaixa, which only
acaixa's runners have: elsewhere `make check ACAIXA_RUNNERS=` skips both, as CI does on GitHub's
runners, where a change to `.acaixa/runners.toml` fails instead.
