# From github.com/xoadev/xoa-base (lint/python.mk): change it here. `make python-lint`: ruff's rules and its layout
# over the repository's Python, PYTHON_FILES (default: the tracked *.py), with the project's own ruff.toml or
# pyproject.toml when it has one; `make python-format` applies the layout and ruff's safe fixes. ruff comes with the
# machine (lint/require.mk).
include $(dir $(lastword $(MAKEFILE_LIST)))require.mk
PYTHON_FILES ?= $(shell git ls-files '*.py')

.PHONY: python-lint python-format
python-lint: ## ruff's rules and layout over the Python
	$(call xoa-require,ruff,0.17.0,https://docs.astral.sh/ruff/installation/)
	$(if $(PYTHON_FILES),@ruff check $(PYTHON_FILES))
	$(if $(PYTHON_FILES),@ruff format --check $(PYTHON_FILES))

python-format: ## Apply ruff's layout and its safe fixes
	$(call xoa-require,ruff,0.17.0,https://docs.astral.sh/ruff/installation/)
	$(if $(PYTHON_FILES),@ruff check --fix $(PYTHON_FILES))
	$(if $(PYTHON_FILES),@ruff format $(PYTHON_FILES))
