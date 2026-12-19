# From github.com/xoadev/xoa-base (infra/infra.mk), which a project's Makefile fetches by commit into
# .xoa-base/<commit>/ and includes: change it there. A project's infrastructure in OpenTofu: infra.yml runs
# `make infra-lint` on every change, `make infra-apply` when the project's workflow is run by hand, and `make infra-check`
# on its schedule.
#
# What the project sets before the include:
#   INFRA            the OpenTofu configuration's folder (default: infra), whose versions.tf takes OpenTofu with a
#                    constraint, `required_version = "~> X.Y"`: its first version is the oldest this machine may run
#   INFRA_PLATFORMS  the platforms whose provider hashes the lock records (default: Linux and macOS, amd64 and arm64)
#   INFRA_VARIABLES  the configuration's input variables that are not secret, as a JSON object ({"name": "value"}),
#                    each passed to its plan as TF_VAR_<name> (default: none; infra.yml's `variables` input)
INFRA ?= infra
INFRA_PLATFORMS ?= linux_amd64 linux_arm64 darwin_amd64 darwin_arm64
INFRA_VARIABLES ?= {}
export INFRA_VARIABLES
INFRA_HOME := $(dir $(lastword $(MAKEFILE_LIST)))
INFRA_TOFU = tofu -chdir=$(INFRA)
INFRA_TOFU_VERSION = $(shell sed -n 's/^ *required_version *= *"[^0-9"]*\([0-9][0-9.]*\).*/\1/p' $(INFRA)/versions.tf)
# Read from the environment rather than expanded by make, so a value keeps any $ it has.
INFRA_TF_VARS = eval "$$(python3 -c 'import json, os, shlex; [print("export", shlex.quote(f"TF_VAR_{name}={value}")) \
  for name, value in json.loads(os.environ["INFRA_VARIABLES"]).items()]')"

# The plan in file $(2), as text, in the run's summary (GITHUB_STEP_SUMMARY, when there is one); a sensitive value prints
# as `(sensitive value)` there, as in the log. A side output: when it fails the operation goes on.
infra-summary = { $(INFRA_TOFU) show -no-color $(2) | python3 $(INFRA_HOME)plan_summary.py "OpenTofu plan: $(1)"; } || \
  echo "::warning::the plan could not be written to the run's summary" >&2

# OpenTofu and Python come with the machine (lint/require.mk). On CI, OpenTofu is the runner's, from acaixa's catalog,
# or on GitHub's runners the newest release of versions.tf's first version, which infra.yml installs; `tofu init`
# refuses one that required_version does not take.
include $(INFRA_HOME)../lint/require.mk
INFRA_REQUIRE_TOFU = $(call xoa-require,tofu,$(INFRA_TOFU_VERSION),https://opentofu.org/docs/intro/install/)
INFRA_REQUIRE_PYTHON = $(call xoa-require,python3,3.9.0,https://www.python.org/downloads/)

.PHONY: infra-lint infra-lock infra-check infra-apply

infra-lint: ## The infrastructure formatted and valid, with the committed provider lock, without credentials
	$(INFRA_REQUIRE_TOFU)
	@$(INFRA_TOFU) fmt -check -recursive
	@$(INFRA_TOFU) init -backend=false -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TOFU) validate

infra-lock: ## Record the providers' hashes for every platform in INFRA_PLATFORMS
	$(INFRA_REQUIRE_TOFU)
	@$(INFRA_TOFU) init -backend=false -input=false > /dev/null
	@$(INFRA_TOFU) providers lock $(addprefix -platform=,$(INFRA_PLATFORMS))

infra-check: ## Fails unless what is deployed is what the infrastructure declares: an empty plan
	$(INFRA_REQUIRE_TOFU)
	$(INFRA_REQUIRE_PYTHON)
	@$(INFRA_TOFU) init -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TF_VARS) && plan=$$(mktemp) && trap 'rm -f "$$plan"' EXIT && code=0 && { \
	  $(INFRA_TOFU) plan -input=false -lock=false -detailed-exitcode -out="$$plan" || code=$$?; \
	  if [ $$code != 1 ]; then $(call infra-summary,check,"$$plan"); fi; exit $$code; }

infra-apply: ## Apply the infrastructure; a plan that destroys or replaces anything stops unless ALLOW_DESTROY=1
	$(INFRA_REQUIRE_TOFU)
	$(INFRA_REQUIRE_PYTHON)
	@$(INFRA_TOFU) init -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TF_VARS) && $(INFRA_TOFU) plan -input=false -out=tfplan
	@$(call infra-summary,apply,tfplan)
	@$(INFRA_TOFU) show -json tfplan | python3 $(INFRA_HOME)plan_destroys.py || test "$(ALLOW_DESTROY)" = 1 || \
	{ echo "the plan destroys or replaces the above: a person reads it and runs make infra-apply ALLOW_DESTROY=1" >&2; exit 1; }
	@$(INFRA_TOFU) apply -input=false tfplan
