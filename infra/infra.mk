# From github.com/xoadev/xoa-base (infra/infra.mk), which a project's Makefile fetches by commit into
# .xoa-base/<commit>/ and includes: change it there. A project's infrastructure in OpenTofu: infra.yml runs
# `make infra-lint` on every change, `make infra-apply` when the project's workflow is run by hand, and `make infra-check`
# on its schedule.
#
# What the project sets before the include:
#   INFRA            the OpenTofu configuration's folder (default: infra), whose versions.tf pins OpenTofu with
#                    `required_version = "= X.Y.Z"`, the version CI installs and the oldest this machine may run
#   INFRA_PLATFORMS  the platforms whose provider hashes the lock records (default: Linux and macOS, amd64 and arm64)
INFRA ?= infra
INFRA_PLATFORMS ?= linux_amd64 linux_arm64 darwin_amd64 darwin_arm64
INFRA_HOME := $(dir $(lastword $(MAKEFILE_LIST)))
INFRA_TOFU = tofu -chdir=$(INFRA)
INFRA_TOFU_VERSION = $(shell sed -n 's/^ *required_version *= *"= *\([0-9.]*\)".*/\1/p' $(INFRA)/versions.tf)

# OpenTofu comes with the machine (lint/require.mk); on CI, infra.yml installs the version versions.tf pins.
include $(INFRA_HOME)../lint/require.mk

.PHONY: infra-lint infra-lock infra-check infra-apply

infra-lint: ## The infrastructure formatted and valid, with the committed provider lock, without credentials
	$(call xoa-require,tofu,$(INFRA_TOFU_VERSION),https://opentofu.org/docs/intro/install/)
	@$(INFRA_TOFU) fmt -check -recursive
	@$(INFRA_TOFU) init -backend=false -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TOFU) validate

infra-lock: ## Record the providers' hashes for every platform in INFRA_PLATFORMS
	$(call xoa-require,tofu,$(INFRA_TOFU_VERSION),https://opentofu.org/docs/intro/install/)
	@$(INFRA_TOFU) init -backend=false -input=false > /dev/null
	@$(INFRA_TOFU) providers lock $(addprefix -platform=,$(INFRA_PLATFORMS))

infra-check: ## Fails unless what is deployed is what the infrastructure declares: an empty plan
	$(call xoa-require,tofu,$(INFRA_TOFU_VERSION),https://opentofu.org/docs/intro/install/)
	@$(INFRA_TOFU) init -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TOFU) plan -input=false -lock=false -detailed-exitcode

infra-apply: ## Apply the infrastructure; a plan that destroys or replaces anything stops unless ALLOW_DESTROY=1
	$(call xoa-require,tofu,$(INFRA_TOFU_VERSION),https://opentofu.org/docs/intro/install/)
	@$(INFRA_TOFU) init -input=false -lockfile=readonly > /dev/null
	@$(INFRA_TOFU) plan -input=false -out=tfplan
	@$(INFRA_TOFU) show -json tfplan | python3 $(INFRA_HOME)plan_destroys.py || test "$(ALLOW_DESTROY)" = 1 || \
	{ echo "the plan destroys or replaces the above: a person reads it and runs make infra-apply ALLOW_DESTROY=1" >&2; exit 1; }
	@$(INFRA_TOFU) apply -input=false tfplan
