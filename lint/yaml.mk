# From github.com/xoadev/xoa-base (lint/yaml.mk): change it here. `make yaml-lint` checks the repository's YAML,
# YAML_FILES (default: the tracked *.yml and *.yaml), with yamlfmt's layout (lint/yamlfmt.yml) and yamllint's rules
# (lint/yamllint.yml), warnings as errors; `make yaml-format` applies the layout. A rule the project changes, for
# all its files or some, goes in YAMLLINT_RULES, as yamllint's rules in flow style, merged over lint/yamllint.yml's,
# with its reason above it; a change of layout, in YAMLFMT_OPTIONS, as yamlfmt's -formatter overrides:
#   # Prose of the cases, one string per line.
#   YAMLLINT_RULES := line-length: {ignore: [panel/reasoner-cases.yaml]}
#   YAMLFMT_OPTIONS := -formatter retain_line_breaks=true
# Both come with the machine (lint/require.mk).
include $(dir $(lastword $(MAKEFILE_LIST)))require.mk
XOA_LINT := $(dir $(lastword $(MAKEFILE_LIST)))
YAML_FILES ?= $(shell git ls-files '*.yml' '*.yaml')
YAMLLINT_RULES ?=
YAMLFMT_OPTIONS ?=
YAMLFMT = yamlfmt -conf $(XOA_LINT)yamlfmt.yml $(YAMLFMT_OPTIONS)

.PHONY: yaml-lint yaml-format
yaml-lint: ## The YAML's layout and yamllint's rules
	$(call xoa-require,yamlfmt,0.21.0,https://github.com/google/yamlfmt#installation)
	$(call xoa-require,yamllint,1.35.0,https://yamllint.readthedocs.io/en/stable/quickstart.html)
	@$(YAMLFMT) -lint $(YAML_FILES)
	@yamllint --strict -d "{extends: $(abspath $(XOA_LINT)yamllint.yml), rules: {$(YAMLLINT_RULES)}}" $(YAML_FILES)

yaml-format: ## Apply the YAML's layout
	$(call xoa-require,yamlfmt,0.21.0,https://github.com/google/yamlfmt#installation)
	@$(YAMLFMT) $(YAML_FILES)
