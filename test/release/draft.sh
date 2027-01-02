#!/usr/bin/env bash
# The step of release.yml that reads the draft, as it is in the workflow, over a `gh` that answers with a draft of
# v1.2.0 at $DRAFT: what it gives the jobs after it, and when it stops them.
set -euo pipefail

DRAFT=$(printf 'a%.0s' {1..40})
OTHER=$(printf 'b%.0s' {1..40})
export DRAFT
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

awk '/^        id: draft$/ { step = 1 } step && /^        run: \|$/ { run = 1; next }
  run && !/^(          |$)/ { exit } run { print substr($0, 11) }' .github/workflows/release.yml >"$tmp/step.sh"
[[ -s "$tmp/step.sh" ]] || {
  echo "release: no step 'draft' in release.yml" >&2
  exit 1
}

gh() {
  case "$1 $2" in
    "release list") echo v1.2.0 ;;
    "release view") echo "$DRAFT" ;;
    *) return 1 ;;
  esac
}
export -f gh

# The step with [commit] in the input: its output in $tmp/output, what it says in $tmp/said.
step() {
  : >"$tmp/output"
  GITHUB_OUTPUT="$tmp/output" GITHUB_SHA=$OTHER PREFIX=v PUBLISH=true COMMIT=$1 \
    bash -e "$tmp/step.sh" >"$tmp/said" 2>&1
}

fail() {
  echo "release: $1" >&2
  cat "$tmp/said" "$tmp/output" >&2
  exit 1
}

for commit in "" "$DRAFT"; do
  step "$commit" || fail "with commit '$commit' the draft at $DRAFT was refused"
  [[ "$(cat "$tmp/output")" == $'tag=v1.2.0\nversion=1.2.0\nsha='"$DRAFT" ]] || fail "with commit '$commit', another output"
done
if step "$OTHER"; then fail "a draft at another commit was accepted"; fi
[[ ! -s "$tmp/output" ]] || fail "a draft at another commit left an output"
grep -q "$DRAFT.*$OTHER" "$tmp/said" || fail "the error does not say both commits"
echo "release: OK"
