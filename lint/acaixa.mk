# From github.com/xoadev/xoa-base (lint/acaixa.mk): change it here. `make acaixa-lint`: the repository's
# .acaixa/runners.toml as acaixa reads it, before it reaches main, where acaixa refusing it leaves every job without a
# runner. `acaixa runners` checks the file and refuses a credential in clear without its `signature`; `acaixa secret
# check` then checks each signature against its fields and the repository, ACAIXA_REPOSITORY (GitHub's in CI, origin's
# elsewhere). A signature carries its signer's public key, so no authorizer's key is needed here: whether the signer
# is one of the secret's authorizers is the central gateway's to say. A sealed credential is left to the central
# gateway, the only one that can open it. acaixa is on acaixa's runners only, the job's own: a repository without the
# file has nothing to check, and a job on GitHub's runners passes ACAIXA_RUNNERS= (empty) to skip it.
include $(dir $(lastword $(MAKEFILE_LIST)))require.mk

ACAIXA_RUNNERS ?= $(wildcard .acaixa/runners.toml)
ACAIXA_REPOSITORY ?= $(or $(GITHUB_REPOSITORY),$(shell git remote get-url origin 2> /dev/null | \
  sed -E 's,\.git$$,,; s,^.*github\.com[:/],,'))

.PHONY: acaixa-lint
acaixa-lint: ## acaixa's check of .acaixa/runners.toml, and each credential's signature for this repository
ifneq ($(ACAIXA_RUNNERS),)
	$(call xoa-require,acaixa,0.3.0,it comes with acaixa's runners; elsewhere ACAIXA_RUNNERS= skips this check)
	@[ -n "$(ACAIXA_REPOSITORY)" ] || \
	  { echo "acaixa-lint: no repository to check the signatures for: set ACAIXA_REPOSITORY=owner/name" >&2; exit 1; }
	@acaixa runners --file "$(ACAIXA_RUNNERS)" > /dev/null
	@# The empty authority has no key to open a sealed credential: its line, which names that key, is not this check's.
	@ca=$$(mktemp -d) && trap 'rm -rf "$$ca"' EXIT && \
	  if ! out=$$(acaixa secret check --internal-destinations --ca "$$ca" --repo "$(ACAIXA_REPOSITORY)" \
	    --file "$(ACAIXA_RUNNERS)" 2>&1); then \
	    failed=$$(awk -v sealed="$$ca/seal.key" '/^FAIL/ && !index($$0, sealed)' <<< "$${out#acaixa: }"); \
	    if [ -n "$$failed" ]; then echo "acaixa-lint: $(ACAIXA_RUNNERS), for $(ACAIXA_REPOSITORY):" >&2; \
	      echo "$$failed" >&2; exit 1; fi; \
	  fi
endif
