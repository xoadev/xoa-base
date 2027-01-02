# xoa-base — task runner. CI runs `make check` across its jobs (check.yml), plus fetch-test and image-test.
include base.mk
# The generic linters, as a project includes them; container/image.mk below brings hadolint.
include lint/markdown.mk lint/yaml.mk lint/shell.mk lint/actions.mk lint/typos.mk lint/editorconfig.mk lint/python.mk
include lint/acaixa.mk

# The website's checks are a Lume plugin and a script, which the test site imports as a project's site does: its
# build runs them, and its a11y task the accessibility check. A copy in build/ is what gets built and broken.
CHECKS_WEB := website
# A project's targets, over the test site; web-test runs its web-check over the copies in build/.
WEB := test/site
include website/web.mk

# The container image's checks run, with the targets a project gets, over the test image of test/image. Those of
# test/image/rejected each break one rule, and the policy must refuse every one.
IMAGE := xoa-base-test:local
IMAGE_DOCKERFILE := test/image/Dockerfile
IMAGE_CONTEXT := test/image
# Writes to its volume under the deployment's restrictions and reads it back.
IMAGE_CHECK = test "$$($$IMAGE_RUN "$$IMAGE" sh -c 'echo ok > /data/probe && busybox cat /data/probe')" = ok
include container/image.mk

# The infrastructure's targets over a configuration with no provider, which needs no credentials; infra.yml runs them.
INFRA := test/infra
include infra/infra.mk

# A project's target, over the SBOMs that vulnerabilities-test makes up.
include vulnerabilities/vulnerabilities.mk

.PHONY: check lint test format acaixa-test content-test fetch-test web-test image-policy-test image-test infra-test infra-summary-test release-test vulnerabilities-test actions-test require-test require-missing require-old

check: lint test ## Everything CI runs but the image check, which needs Docker
	@echo "check: OK"

lint: md-lint yaml-lint shell-lint actions-lint typos-lint editorconfig-lint python-lint acaixa-lint ## The Markdown, YAML, shell scripts, workflows, Python and runners file, and the checks' sources
	@deno fmt --check test/*.ts
	@deno lint test/*.ts
	@cd $(CHECKS_WEB) && deno fmt --check && deno lint

format: md-format yaml-format shell-format python-format ## Format the Markdown, the YAML, the Python and the checks' sources
	@deno fmt test/*.ts
	@cd $(CHECKS_WEB) && deno fmt

test: content-test web-test image-policy-test infra-test infra-summary-test release-test vulnerabilities-test actions-test require-test acaixa-test ## The website's checks over the test site, the image policy over the test Dockerfiles, the plan check, the release's commit, the vulnerabilities', actions-lint's wait, xoa-require and acaixa-lint

infra-test: ## plan_destroys.py's doctests, a destroying plan stopping infra-apply, and INFRA_VARIABLES reaching the plan as they are
	$(INFRA_REQUIRE_PYTHON)
	@python3 -m doctest infra/plan_destroys.py infra/plan_summary.py
	@echo '{"resource_changes": [{"address": "x", "change": {"actions": ["delete"]}}]}' | \
	  { ! python3 infra/plan_destroys.py 2>/dev/null; }
	@export INFRA_VARIABLES='{"space": "it'\''s $$HOME"}' && $(INFRA_TF_VARS) && \
	  { [ "$$TF_VAR_space" = 'it'\''s $$HOME' ] || { echo "infra: TF_VAR_space is '$$TF_VAR_space'" >&2; exit 1; }; }
	@echo "infra: OK"

infra-summary-test: ## The plan in the run's summary on check and apply, a sensitive value masked, an empty plan said so
	$(INFRA_REQUIRE_TOFU)
	@tmp=$$(mktemp -d) && trap 'rm -rf "$$tmp"' EXIT && cp -r test/infra "$$tmp/infra" && \
	run() { GITHUB_STEP_SUMMARY="$$tmp/$$1" $(MAKE) --no-print-directory "infra-$$2" INFRA="$$tmp/infra" > /dev/null 2>&1; } && \
	{ ! run changes check; } && grep -q 'OpenTofu plan: check' "$$tmp/changes" && grep -q 'will be created' "$$tmp/changes" && \
	grep -q '(sensitive value)' "$$tmp/changes" && ! grep -q 'hunter2' "$$tmp/changes" && \
	run applied apply && grep -q 'OpenTofu plan: apply' "$$tmp/applied" && \
	run empty check && grep -q 'No changes' "$$tmp/empty" && \
	: > "$$tmp/infra/main.tf" && { ! run destroys apply; } && grep -q 'will be destroyed' "$$tmp/destroys" || \
	{ echo "infra-summary: a summary is not what it should be" >&2; tail -n +1 "$$tmp"/changes "$$tmp"/applied "$$tmp"/empty "$$tmp"/destroys >&2; exit 1; }
	@echo "infra-summary: OK"

release-test: ## release.yml's draft step publishes the draft's commit, and with `commit` refuses another one
	@test/release/draft.sh

vulnerabilities-test: ## check.py's doctests and its cases, over made-up SBOMs and databases and with nothing else to reach
	@python3 -m doctest vulnerabilities/check.py
	@python3 test/vulnerabilities/test.py

# A project in build/ would be given this repository's configuration.
actions-test: ## actions-lint takes a wait of three days and not of two, and a project's own configuration before lint/zizmor.yml
	@tmp=$$(mktemp -d) && trap 'rm -rf "$$tmp"' EXIT && git init -q "$$tmp" && mkdir -p "$$tmp/.github/workflows" && \
	printf 'include $(CURDIR)/base.mk\ninclude $(CURDIR)/lint/actions.mk\n' > "$$tmp/Makefile" && \
	printf '%s\n' 'name: x' 'on: push' 'permissions: {}' 'concurrency: x' 'jobs:' '  x:' '    runs-on: ubuntu-latest' \
	  '    steps:' '      - run: "true"' > "$$tmp/.github/workflows/x.yml" && \
	lint() { printf '%s\n' 'version: 2' 'updates:' '  - package-ecosystem: npm' '    directory: /' '    schedule:' \
	  '      interval: weekly' '    cooldown:' "      default-days: $$1" > "$$tmp/.github/dependabot.yml"; \
	  out=$$($(MAKE) --no-print-directory -C "$$tmp" actions-lint 2>&1); } && \
	refused() { ! lint "$$1" && grep -q 'insufficient default-days' <<< "$$out"; } && \
	{ lint 3 && refused 2 && echo 'rules: {}' > "$$tmp/.github/zizmor.yml" && refused 3 && lint 7; } || \
	{ echo "actions: the wait is not the one of the configuration: $$out" >&2; exit 1; }
	@echo "actions: OK"

require-test: ## xoa-require says which tool is missing or too old, and how to get it
	@for case in "missing:is not in the PATH" "old:is older than 999.0.0"; do \
	  if out=$$($(MAKE) --no-print-directory "require-$${case%%:*}" 2>&1); then echo "require: $${case%%:*} passed" >&2; exit 1; fi; \
	  grep -q "$${case#*:}: how to get it" <<< "$$out" || { echo "require: $${case%%:*}: $$out" >&2; exit 1; }; \
	done; echo "require: OK"
# test/acaixa/runners.toml is signed for xoadev/xoa-base; each of test/acaixa/rejected breaks it one way, and an acaixa
# that fails without naming a credential must fail the check too. ACAIXA_RUNNERS= skips it, as it skips acaixa-lint.
acaixa-test: ## acaixa-lint passes test/acaixa/runners.toml for its repository, and refuses it for another, each rejected and an acaixa that fails
ifeq ($(ACAIXA_RUNNERS),)
	@echo "acaixa: skipped, ACAIXA_RUNNERS is empty"
else
	@$(MAKE) --no-print-directory acaixa-lint ACAIXA_RUNNERS=test/acaixa/runners.toml ACAIXA_REPOSITORY=xoadev/xoa-base
	@for case in "runners.toml:xoadev/other:does not hold" "rejected/changed.toml:xoadev/xoa-base:does not hold" \
	  "rejected/unsigned.toml:xoadev/xoa-base:lack a \`signature\`" "rejected/unknown.toml:xoadev/xoa-base:unknown field" \
	  "rejected/sealed.toml:xoadev/xoa-base:a secret sealed by" \
	  "rejected/sealed-first.toml:xoadev/xoa-base:does not hold"; do \
	  IFS=: read -r file repository reason <<< "$$case"; \
	  if out=$$($(MAKE) --no-print-directory acaixa-lint ACAIXA_RUNNERS="test/acaixa/$$file" \
	    ACAIXA_REPOSITORY="$$repository" 2>&1); then echo "acaixa: $$file for $$repository passed" >&2; exit 1; fi; \
	  grep -qF "$$reason" <<< "$$out" || { echo "acaixa: $$file for $$repository: $$out" >&2; exit 1; }; \
	done
	@mkdir -p build/acaixa && printf '%s\n' '#!/bin/sh' 'case "$$1" in --version) echo "acaixa 0.3.0" ;; runners) ;;' \
	  '*) echo "error: unexpected argument" >&2; exit 1 ;; esac' > build/acaixa/acaixa && chmod +x build/acaixa/acaixa
	@if out=$$(PATH="$$PWD/build/acaixa:$$PATH" $(MAKE) --no-print-directory acaixa-lint \
	  ACAIXA_RUNNERS=test/acaixa/runners.toml ACAIXA_REPOSITORY=xoadev/xoa-base 2>&1); then \
	  echo "acaixa: an acaixa that fails passed" >&2; exit 1; fi; \
	  grep -qF "unexpected argument" <<< "$$out" || { echo "acaixa: an acaixa that fails: $$out" >&2; exit 1; }
	@echo "acaixa: OK"
endif

require-missing:
	$(call xoa-require,xoa-base-no-such-tool,1.0.0,how to get it)
require-old:
	$(call xoa-require,bash,999.0.0,how to get it)

# The test site is monolingual; the bilingual one is the same with test/site-en.yml added and its home translated.
content-test: ## The tests of content.ts (pages, sections, items, collections, languages) and of the modules' pinned versions
	@cd $(CHECKS_WEB) && deno test --allow-read --allow-write content_test.ts deps_test.ts

web-test: ## The website's checks over the test site, monolingual and bilingual, and what must fail
	@rm -rf build && mkdir build && cp -r test/site build/site
	@$(MAKE) --no-print-directory web-check WEB=build/site
	@cp -r build/site build/bilingual && rm -rf build/bilingual/_site && cp test/site-en.yml build/bilingual/_texts/en.yml
	@printf '%s\n' 'export const DEFAULT_LANGUAGE = "es";' 'export const LANGUAGES = { es: { name: "Español", locale: "es_ES" }, en: { name: "English", locale: "en_US" } };' > build/bilingual/_languages.ts
	@cd build/bilingual && deno fmt _languages.ts
	@sed -i 's/^id: index$$/id: index\nlang: [es, en]/' build/bilingual/index.vto
	@$(MAKE) --no-print-directory web-check WEB=build/bilingual
	@# Broken output must fail the installed SEO and policy checks.
	@deno run --allow-read --allow-write=build --allow-run test/rejections.ts

image-policy-test: ## The image policy passes the test image and test/image/accepted, and refuses each of test/image/rejected
	@$(IMAGE_SH) lint $(IMAGE_DOCKERFILE) test/image/accepted/*.Dockerfile
	@for dockerfile in test/image/rejected/*.Dockerfile; do \
	  if $(IMAGE_SH) lint "$$dockerfile" 2>/dev/null; then echo "image policy: $$dockerfile should fail" >&2; exit 1; fi; \
	done; echo "image policy: OK"

# The same image with a server that ignores SIGTERM must be refused, and for that reason.
image-test: ## The image's lint and check over the test image, for both architectures. Needs Docker
	@$(MAKE) --no-print-directory image-lint image-check PLATFORMS=linux/amd64,linux/arm64
	@$(MAKE) --no-print-directory image-oci OCI=build/image.tar PLATFORMS=linux/amd64,linux/arm64
	@tar -xOf build/image.tar index.json | grep -q '"mediaType"' || { echo "image oci: no OCI index in the archive" >&2; exit 1; }
	@if out=$$($(MAKE) --no-print-directory image-check IMAGE_DOCKERFILE=test/image/ignores-sigterm.Dockerfile 2>&1); then \
	  echo "$$out"; echo "image check: a server that ignores SIGTERM should fail" >&2; exit 1; \
	elif ! echo "$$out" | grep -q 'it ignores SIGTERM'; then echo "$$out"; echo "image check: failed for another reason" >&2; exit 1; fi
	@echo "image check: OK"

# The snippet is the README's, as a project copies it, so what is documented is what is tested.
XOA_BASE_TEST ?= $(shell git rev-parse HEAD)
fetch-test: ## A scratch project takes xoa-base at XOA_BASE_TEST as the README says: image policy fetched, site's plugin imported
	@rm -rf build/fetch && mkdir -p build/fetch && cp test/image/Dockerfile build/fetch/ && cp -r test/site build/fetch/web
	@sed -i -e 's#"xoa-web/": "../../website/"#"xoa-web/": "https://raw.githubusercontent.com/xoadev/xoa-base/$(XOA_BASE_TEST)/website/"#' \
	  -e 's#"frozen": true#"frozen": false#' build/fetch/web/deno.json && rm build/fetch/web/deno.lock
	@git init -q build/fetch && mkdir -p build/fetch/.github/workflows && printf 'jobs:\n  image:\n    uses: xoadev/xoa-base/.github/workflows/image.yml@%s # vX.Y.Z\n' \
	  $(XOA_BASE_TEST) > build/fetch/.github/workflows/image.yml
	@printf 'IMAGE_DOCKERFILE := Dockerfile\n' > build/fetch/Makefile
	@awk '/<!-- fetch -->/ { on = 1; next } on && /^```make/ { inside = 1; next } inside && /^```/ { exit } inside' README.md \
	  >> build/fetch/Makefile
	@printf 'policy:\n\t@$$(IMAGE_SH) lint $$(IMAGE_DOCKERFILE)\n' >> build/fetch/Makefile
	@$(MAKE) --no-print-directory -C build/fetch policy
	@$(MAKE) --no-print-directory -C build/fetch | grep -q '^  image-lint ' || { echo "fetch: make help lists no image-lint" >&2; exit 1; }
	@cd build/fetch/web && deno task build
	@test -f build/fetch/.xoa-base/$(XOA_BASE_TEST)/.fetched
	@# A workflow using xoa-base's linters action at another commit: make refuses to pick one.
	@printf 'jobs:\n  lint:\n    steps:\n      - uses: xoadev/xoa-base/.github/actions/linters@%s\n' $$(printf '0%.0s' $$(seq 40)) \
	  > build/fetch/.github/workflows/lint.yml
	@if out=$$($(MAKE) --no-print-directory -C build/fetch policy 2>&1); then echo "fetch: two commits accepted" >&2; exit 1; \
	elif ! echo "$$out" | grep -q 'one commit, in every uses: line'; then echo "$$out" >&2; exit 1; fi
	@# No workflow calls xoa-base yet: make says to add one first.
	@mv build/fetch/.github/workflows build/fetch/.github/held
	@if out=$$($(MAKE) --no-print-directory -C build/fetch policy 2>&1); then echo "fetch: no workflow accepted" >&2; exit 1; \
	elif ! echo "$$out" | grep -q 'no workflow calls xoa-base yet'; then echo "$$out" >&2; exit 1; fi
	@mv build/fetch/.github/held build/fetch/.github/workflows
	@# The site imports xoa-base at a commit the workflows no longer call alone: its build says where to move it.
	@if out=$$(cd build/fetch/web && deno task build 2>&1); then echo "fetch: a site behind the workflows built" >&2; exit 1; \
	elif ! echo "$$out" | grep -q 'move xoa-web/'; then echo "$$out" >&2; exit 1; fi
	@echo "fetch: OK"
