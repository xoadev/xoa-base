# From github.com/xoadev/xoa-base (lint/actions.mk): change it here. `make actions-lint`: actionlint over
# .github/workflows, shellchecking their run: blocks when shellcheck is there too, and zizmor's security audits over
# the workflows and actions; with GH_TOKEN set, zizmor also runs its online audits (impostor commits, known vulnerable
# actions). A project's own runner labels go in its .github/actionlint.yaml, and an audit it turns off, with its
# reason, in its .github/zizmor.yml. zizmor reads one configuration alone: a project with its own says in it too what
# it wants of lint/zizmor.yml, which is for the one that has none. Both tools come with the machine (lint/require.mk).
include $(dir $(lastword $(MAKEFILE_LIST)))require.mk
ZIZMOR_DEFAULT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))zizmor.yml)
ZIZMOR_OWN = $(wildcard .github/zizmor.yml .github/zizmor.yaml zizmor.yml zizmor.yaml)$(ZIZMOR_CONFIG)

.PHONY: actions-lint
actions-lint: ## actionlint and zizmor over the workflows and actions
	$(call xoa-require,actionlint,1.7.0,https://github.com/rhysd/actionlint#install)
	$(call xoa-require,zizmor,1.30.0,https://docs.zizmor.sh/installation/)
	@actionlint
	@zizmor --quiet $(if $(ZIZMOR_OWN),,--config $(ZIZMOR_DEFAULT)) .
