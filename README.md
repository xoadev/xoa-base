# xoa-base

The checks and workflows shared by XOA Desarrollo's projects, for anyone to use: they need no
credentials.

| Folder       | For                                                                       |
| ------------ | ------------------------------------------------------------------------- |
| `website/`   | A static Lume site; what it checks, in `website/mod.ts` and `a11y.ts`     |
| `container/` | A container image; what it checks, in `container/image.mk` and `image.sh` |
| `infra/`     | A project's infrastructure in OpenTofu; its targets, in `infra/infra.mk`  |
| `vulnerabilities/` | Known vulnerabilities in what an SBOM lists, in `vulnerabilities/check.py` |
| `lint/`      | The linters any repository may need, one `.mk` each                       |
| `base.mk`    | What every Makefile shares: bash with pipefail and `make help`            |

## Using it in a project

A project names one release of this repository, by its commit, and never edits what it takes from
it: a change goes here, and the project moves to the release that brings it.

**The CI names the commit**, in the `uses:` lines of the workflows that call this repository's
workflows or actions, with its version beside it, which Dependabot's `github-actions` ecosystem
moves, with the same three days' cooldown as everything else. For an image,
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

**`vulnerabilities/`**: a project whose releases carry CycloneDX SBOMs, in JSON, includes
`vulnerabilities/vulnerabilities.mk` and runs `make vulnerabilities-check` with one or more of them.
osv-scanner downloads the databases of [OSV](https://osv.dev) and compares on the runner, so nobody
is sent the list of what the project uses. High or critical fails, and so does what nobody has given
a severity; medium, low and RustSec's `unmaintained`, `unsound` and `notice` are only said. It
looks at npm, crates.io, Pub, Maven, Swift and Debian, by each component's purl. With npm, whose
database is over 200 MB, it takes some minutes.

It also fails when it cannot check, and says why: a database missing or damaged, an SBOM with no
package it can look at, a purl or a version it does not understand, or packages of an ecosystem that
may have advisories and is not supported yet (PyPI, Ubuntu, Alpine, Go…), which is added to
`check.py`, with its tests, when a project needs it. In every run osv-scanner must find a known
vulnerability of each ecosystem, and show that it reads every advisory on the project's packages,
before anything it says is taken.

- **Before a release**, in the target that builds it, once its SBOM is made. `release.yml`'s build
  installs no tool: where its runner does not bring osv-scanner, as GitHub's do not, a job of the
  project's that the release `needs` makes the SBOM and checks it.

  ```make
  release-files: release/myapp.cdx.json
  	@$(MAKE) --no-print-directory vulnerabilities-check VULNERABILITIES_SBOMS=release/myapp.cdx.json
  ```

- **Every day**, on the SBOMs of the last release, since what was clean when it was published may
  not be today:

  ```yaml
  name: vulnerabilities
  on:
    schedule:
      - cron: "23 5 * * *"
    workflow_dispatch:
  permissions:
    contents: read
  jobs:
    check:
      runs-on: ubuntu-latest
      timeout-minutes: 20
      steps:
        - uses: actions/checkout@<sha> # vX.Y.Z
          with:
            persist-credentials: false
        - uses: xoadev/xoa-base/.github/actions/osv-scanner@<sha> # vX.Y.Z
        - env:
            GH_TOKEN: ${{ github.token }}
          run: |
            gh release download --pattern '*.cdx.json' --dir build/sboms
            make vulnerabilities-check VULNERABILITIES_SBOMS="$(echo build/sboms/*.cdx.json)"
  ```

  `build/vulnerabilities.json` holds the `findings`, and in `not_compared` the advisories on its
  packages that do not say which versions they affect, in a stable order: the same ones give the
  same file, so a workflow that keeps the day before's speaks only of what is new. When the check
  could not be made there is no file.

- **An exception** goes in the project's `osv-scanner.toml`, with a reason and a date, both
  demanded. It counts through that day, in UTC, and no more:

  ```toml
  [[IgnoredVulns]]
  id = "GHSA-xxxx-xxxx-xxxx"
  reason = "only on Windows, where this does not run"
  effectiveUntil = 2027-06-30
  ```

- **What it does not see** is what the SBOM does not list: a library compiled into a binary, code
  copied into the repository, the base image when the SBOM is only of the project's dependencies.
  Nor what the SBOM marks as not shipped (`scope: excluded`). What is in no
  ecosystem of OSV's (`pkg:generic`, an image), what has no purl or no version, and `pkg:github`,
  where OSV has advisories of some actions, are not looked at either: they are counted and said. And
  an advisory that does not say which versions it affects matches none: it is said too, and does not
  fail. One of Maven's that only lists versions is compared as they are written: `1.0` is not its
  `1.0.0`. A Swift package is its repository's address, whatever its case: one pinned to a branch or
  a commit has no version to compare and counts as such, and one that the project takes from a fork
  or from an address it has moved from is not recognised.

- **Debian's packages**, those of an image's base, are compared with the advisories of their own
  release, which the purl's `distro` says (`debian-12`), and by their source package, which its
  `upstream` says, or a component with `arch=source`. In an SBOM that says some, a package without
  it is its own source; of one that says none, the packages are looked for by their own name and
  listed in the output, since `libc6` alone finds nothing of glibc's. Only what the release already
  has a fix for fails, if it is high, critical or has no severity: taking a newer base image, or
  upgrading the package in it, is the answer. What has no fix yet is said, a line for each package,
  and starts to fail the day there is one, which the daily check sees; OSV does not say whether
  Debian plans to fix it. An advisory of Debian's security team (DSA, DLA) counts for what it adds
  to the CVEs it names, which are what an exception names too. A release that is not known stops the
  check, and so does one whose vulnerabilities without a fix OSV no longer has, as Debian 11: an old
  image would pass for a clean one.

- **The network** it needs is `osv-vulnerabilities.storage.googleapis.com`, where the databases are.
  Never open `api.osv.dev` nor `api.deps.dev` to the job: they are the services that are sent the
  list, and closed, no option nor change of osv-scanner can send it.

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
`make vulnerabilities-test` needs osv-scanner, Python 3.11 and openssl,
`make image-test` needs Docker with buildx and QEMU, and `make fetch-test` needs this commit on
GitHub (`XOA_BASE_TEST=<sha>` for another). `acaixa-lint` and `acaixa-test` need acaixa, which only
acaixa's runners have: elsewhere `make check ACAIXA_RUNNERS=` skips both, as CI does on GitHub's
runners, where a change to `.acaixa/runners.toml` fails instead.
