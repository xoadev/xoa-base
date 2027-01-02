# From github.com/xoadev/xoa-base (vulnerabilities/vulnerabilities.mk), which a project's Makefile fetches by commit
# into .xoa-base/<commit>/ and includes: change it there. `make vulnerabilities-check` looks for known vulnerabilities
# in what the project's CycloneDX SBOMs list, before a release and every day on the last one. It sends nobody that list:
# osv-scanner downloads OSV's databases and compares on this machine. What fails, what is only said and what an
# exception needs are in check.py's first lines.
#
# What the project sets before the include, or on the command line:
#   VULNERABILITIES_SBOMS   the SBOMs, CycloneDX in JSON, one or more
#   VULNERABILITIES_CONFIG  the file with the exceptions (default: osv-scanner.toml, when there is one)
#   VULNERABILITIES_REPORT  where the findings are left as JSON, in a stable order, to compare with another day's
#                           (default: build/vulnerabilities.json); when the check could not be made there is no file
VULNERABILITIES_SBOMS ?=
VULNERABILITIES_CONFIG ?= $(wildcard osv-scanner.toml)
VULNERABILITIES_REPORT ?= build/vulnerabilities.json
VULNERABILITIES_HOME := $(dir $(lastword $(MAKEFILE_LIST)))

# osv-scanner and Python (3.11 brings tomllib) come with the machine (lint/require.mk).
include $(VULNERABILITIES_HOME)../lint/require.mk

.PHONY: vulnerabilities-check
vulnerabilities-check: ## Known vulnerabilities in what VULNERABILITIES_SBOMS list, compared on this machine
	$(call xoa-require,osv-scanner,2.8.1,https://google.github.io/osv-scanner/installation/)
	$(call xoa-require,python3,3.11.0,https://www.python.org/downloads/)
	@python3 $(VULNERABILITIES_HOME)check.py --config "$(VULNERABILITIES_CONFIG)" \
	  --report "$(VULNERABILITIES_REPORT)" $(VULNERABILITIES_SBOMS)
