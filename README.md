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

A project names one commit of this repository and never edits what it takes from it: a change goes
here, and the project moves to the new commit. Until this repository's first release that commit is
one of `main`; from then on it is a release's.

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
`big-runner: '"ubuntu-24.04-arm"'`.

**`lint/`**: the project includes the linters it needs the same way
(`include .xoa-base/$(XOA_BASE)/lint/markdown.mk`, and so on) and puts their targets in its `lint`.
Each says in its first lines what it checks and how. The tools come with the machine, never with
`make`: they belong in the images of XOA's runners and agent (by-fros/cloud), a public repository's
job on GitHub's runners installs them with `uses: xoadev/xoa-base/.github/actions/linters@<sha>`
after `actions/setup-go`, anywhere else they are installed by hand, and a `.mk` fails saying which
one is missing or too old. `editorconfig.mk` checks the project's own `.editorconfig`, which
`shell.mk`'s shfmt also follows.

**`website/`** is a Lume plugin the site imports by the same commit, and `website/web.mk` its
targets, included like the others: how, and the format of the site's prose it reads, in
[`website/README.md`](website/README.md).

**`infra/`**: a project whose cloud is declared in OpenTofu includes `infra/infra.mk` and calls
`.github/workflows/infra.yml` from its own workflow, as that file's first lines show: every change
is linted and its provider lock checked without credentials, `apply` runs on demand and `check` on
a schedule, and a plan that destroys or replaces anything stops for a person
(`make infra-apply ALLOW_DESTROY=1`). Its configuration's `versions.tf` pins OpenTofu with
`required_version = "= X.Y.Z"`, the one place that version is written. Only taking the cloud's
identity is particular to a provider: one input per provider, Google Cloud's today.

**Releases** are this repository's own workflows too. `release-draft.yml` rewrites, on every push to
`main`, the draft of the next version that convco reads in the Conventional Commits; `release.yml`,
run by hand, publishes it and makes its tag. A project calls them the same way, the draft from a
push to `main` and the publication from a `workflow_dispatch`: a release alone, or one with an
artifact, which `release.yml` builds with the project's make target and publishes with its files
and image (its first lines show how). A project whose image is built with `container/image.mk`
publishes it with `image-release.yml` instead. One that releases several things calls both with
a `tag-prefix` each.

**Runners**: each job runs on one of two sizes. The light one (the title, the drafts, a release
alone, the website's check, the infrastructure's) needs only bash, git, gh and curl; the big one
builds the project or needs Docker (an image, a release's build, publishing its image). A project
passes each as JSON in the inputs `light-runner` and `big-runner`, such as
`'["xoa-selfhosted","x64"]'`. Without them, a private repository takes the Actions variables
`LIGHT_RUNNER` and `BIG_RUNNER` of its organization or its own, and anything else runs on GitHub's:
a public repository's pull requests come from anyone, so it never takes an organization's runners
unless it names them itself.

## Development

`make help` lists the targets and what each checks; CI runs `make check` across its jobs, plus
`fetch-test` and `image-test`. Beyond Deno, `make image-test` needs Docker with buildx and QEMU, and
`make fetch-test` needs this commit on GitHub (`XOA_BASE_TEST=<sha>` for another).
