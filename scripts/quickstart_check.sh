#!/usr/bin/env bash
# Walk specs/004-claude-local-runner/quickstart.md (T092) in one command.
#   scripts/quickstart_check.sh                    steps 2 and 4 (free, no real CLI)
#   scripts/quickstart_check.sh --with-acceptance  adds step 3 (PAID: real sessions)
# Step 1, the spike, is recorded in s4-findings.md and is not repeated here.
set -u
cd "$(git rev-parse --show-toplevel)" || exit 2
fail=0
pass() { printf 'PASS  %s\n' "$1"; }
bad() { printf 'FAIL  %s\n' "$1"; fail=1; }

# Prints the number of factory/ord_* sessions; exits non-zero when the listing cannot be read
# or is not a JSON list, so an unreadable listing never certifies "0 remain".
sessions() {
  local out
  out=$(claude agents --json --all) || return 1
  printf '%s' "$out" | python3 -c '
import json, sys
data = json.load(sys.stdin)
if not isinstance(data, list):
    sys.exit(1)
print(sum(1 for s in data if isinstance(s, dict) and str(s.get("name", "")).startswith("factory/ord_")))
' 2>/dev/null
}

echo "== Step 2: default suite (no spend) =="
out=$(uv run pytest -q 2>&1); rc=$?
printf '%s\n' "$out" | tail -3
skipped=$(printf '%s' "$out" | grep -qi skipped && echo yes || echo no)
if [ $rc -ne 0 ]; then
  bad "suite failed"
elif [ "$skipped" = no ]; then
  pass "suite passes with 0 skipped"
elif [ "$(uname -s)" != "Linux" ]; then
  # tests/integration/test_resolve.py reads process start identity from /proc and skips elsewhere.
  pass "suite passes (skips are expected off Linux: process start identity is read from /proc)"
else
  bad "suite skipped tests on Linux"
fi

if [ "${1:-}" = "--with-acceptance" ]; then
  echo "== Step 3: real-CLI acceptance (PAID; type yes at the prompt) =="
  if SF_ACCEPTANCE=1 task acceptance:claude-local; then pass "acceptance exit 0"; else bad "acceptance failed"; fi
  if command -v claude >/dev/null; then
    if n=$(sessions); then
      [ "$n" = "0" ] && pass "0 sessions named factory/ord_* remain" || bad "$n factory/ord_* sessions remain (claude stop <id>; claude rm <id>)"
    else
      bad "could not read the session listing (claude agents --json --all); cleanup unverified"
    fi
  else
    bad "claude not on PATH; cannot check leftover sessions"
  fi
  if grep -q '| pass |' specs/004-claude-local-runner/acceptance-runs.md; then
    pass "acceptance-runs.md has a pass line"
  else
    bad "acceptance-runs.md has no pass line (commit the line your run printed)"
  fi
fi

echo "== Step 4: cleanup check =="
left=$(git branch --list 'factory/*')
if [ -z "$left" ]; then pass "no factory/* branches"; else bad "leftover branches:"; printf '%s\n' "$left"; fi

unverified=""
if [ -n "${SF_RUNNER_ROOT:-}" ]; then
  if [ ! -e "$SF_RUNNER_ROOT" ]; then
    pass "runner root does not exist, so no ord_* leftovers: $SF_RUNNER_ROOT"
  elif [ ! -d "$SF_RUNNER_ROOT" ]; then
    bad "SF_RUNNER_ROOT is not a directory: $SF_RUNNER_ROOT"
  elif ls -d "$SF_RUNNER_ROOT"/ord_* >/dev/null 2>&1; then
    bad "leftover ord_* directories under $SF_RUNNER_ROOT"
    ls -d "$SF_RUNNER_ROOT"/ord_*
  else
    pass "no ord_* directories under $SF_RUNNER_ROOT"
  fi
else
  unverified=" (runner-root ord_* leftovers NOT checked: set SF_RUNNER_ROOT=<root> to check)"
  echo "NOTE  SF_RUNNER_ROOT unset; the ord_* directory check of quickstart step 4 was skipped"
fi

echo
if [ $fail -eq 0 ]; then echo "ALL CHECKS PASSED$unverified"; else echo "SOME CHECKS FAILED"; fi
exit $fail
