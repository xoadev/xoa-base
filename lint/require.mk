# From github.com/xoadev/xoa-base (lint/require.mk): change it here. The other .mk files include it.
#
# The tools come with the machine, never with make: on acaixa's runners from acaixa's catalog, on GitHub's from
# .github/actions/linters, and anywhere else they are installed by hand. $(call xoa-require,tool,minimum,how to install
# it) is a recipe line that fails, saying what is missing, unless `tool` is in the PATH at that version or newer.
ifndef xoa-require
# The first X.Y.Z of `tool --version`. awk rather than grep | head: it never fails on no match, nor closes the pipe
# early, either of which pipefail would turn into a silent exit before the message.
XOA_REQUIRE_VERSION := awk '!found && match($$0, /[0-9]+\.[0-9]+\.[0-9]+/) { print substr($$0, RSTART, RLENGTH); found = 1 }'
define xoa-require
	@if ! command -v $(1) > /dev/null; then \
	  echo "xoa-base: $(1) $(2) or newer is needed and is not in the PATH: $(3)" >&2; exit 1; \
	fi; \
	version=$$($(1) --version 2> /dev/null | $(XOA_REQUIRE_VERSION)) || \
	  { echo "xoa-base: $(1) --version fails: $(3)" >&2; exit 1; }; \
	if [ -z "$$version" ]; then \
	  echo "xoa-base: $(1) --version says no X.Y.Z, and $(2) or newer is needed: $(3)" >&2; exit 1; \
	elif [ "$$(printf '%s\n' "$(2)" "$$version" | sort -V | head -1)" != "$(2)" ]; then \
	  echo "xoa-base: $(1) $$version is older than $(2): $(3)" >&2; exit 1; \
	fi
endef
endif
