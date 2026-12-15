#!/usr/bin/env bash
# Spike R3 for specs/007-order-cli (research.md R3). Run once on the operator Mac BEFORE the tasks stage.
#
#   scripts/spike_runner_home.sh            # uses ~/.software-factory/runner-home
#   SF_SPIKE_MODEL=<model> scripts/spike_runner_home.sh
#
# PAID: steps 3 and 4 start two short Claude sessions. Prints one PASS/FAIL/INFO line per step and no
# secret, path content or model text. Paste the output into research.md R3 "Result".
# The runner home is kept (it becomes the real one); the throwaway repo is removed.
set -u

real_home=$(python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)')
data_dir="${SF_HOME:-$real_home/.software-factory}"
rh="$data_dir/runner-home"
model="${SF_SPIKE_MODEL:-haiku}"
fail=0
pass() { printf 'PASS  %s\n' "$1"; }
bad() { printf 'FAIL  %s\n' "$1"; fail=1; }
info() { printf 'INFO  %s\n' "$1"; }

# --- 1. empty runner home, 0700, none of the FR-010 locations ---------------------------------------
mkdir -p "$data_dir" && chmod 700 "$data_dir"
mkdir -p "$rh" && chmod 700 "$rh"
unsafe=0
for p in .ssh .config/gh .git-credentials .netrc .aws .config/gcloud .azure .kube .docker/config.json .npmrc .pypirc; do
  [ -e "$rh/$p" ] || [ -L "$rh/$p" ] && unsafe=1
done
mode=$(python3 -c 'import os, stat, sys; print(oct(stat.S_IMODE(os.lstat(sys.argv[1]).st_mode))[2:])' "$rh")
if [ "$unsafe" = 0 ] && [ "$mode" = 700 ]; then pass "1 runner home exists, 0700, no credential locations"; else bad "1 runner home unsafe or wrong mode"; fi

# --- 2. authentication under the runner HOME -------------------------------------------------------
# On macOS, `claude auth login` keeps its credential in the login keychain, which it finds through HOME,
# so a login under the runner home fails ("Couldn't save your login"). The fallback is a long-lived token
# from `claude setup-token` (run under the real HOME), kept 0600 in the data dir, outside the runner home,
# and passed to runner-home sessions as CLAUDE_CODE_OAUTH_TOKEN.
token_file="$data_dir/runner-token"
tok=""
rclaude() {
  if [ -n "$tok" ]; then HOME="$rh" CLAUDE_CODE_OAUTH_TOKEN="$tok" claude "$@"; else HOME="$rh" claude "$@"; fi
}
authed() { rclaude auth status --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
sys.exit(0 if isinstance(d, dict) and d.get("loggedIn") is True else 1)'; }
# On macOS the login keychain is found through the user session, not HOME: an existing login can be READ
# under the runner home even though a new one cannot be SAVED there. So try with no token first, then a
# saved token, and ask for a new one only if both fail.
if ! authed && [ -f "$token_file" ]; then
  tok=$(command cat "$token_file")
  authed || tok=""
fi
# Never on macOS: a login there asks the keychain under the wrong HOME and pops "Keychain Not Found".
if ! authed && [ -z "$tok" ] && [ "$(uname -s)" != Darwin ]; then
  info "2 not signed in under the runner home; trying: HOME=<runner home> claude auth login"
  # Inherit the terminal: an explicit /dev/tty redirect makes Bun fail on macOS (EINVAL, kqueue).
  rclaude auth login || true
fi
if ! authed; then
  info "2 keychain login does not work under another HOME on macOS; using a token instead."
  info "2 In another terminal run:  claude setup-token   then paste the token here (input hidden) and press Enter:"
  IFS= read -rs tok; echo
  if [ -n "$tok" ]; then
    (umask 077 && printf '%s' "$tok" >"$token_file")
    chmod 600 "$token_file"
  fi
fi
if [ -f "$rh/.claude/.credentials.json" ]; then info "2 auth source: a credentials file inside the runner home"
elif [ -n "$tok" ]; then info "2 auth source: the saved setup-token"
else info "2 auth source: neither a token nor a runner-home file (the operator keychain login is read)"; fi
if authed; then
  if [ -n "$tok" ]; then pass "2 signed in under the runner home with a setup-token (keychain login is not usable)"
  else pass "2 claude auth status is signed in under the runner home"; fi
else
  bad "2 cannot sign in under the runner home"
  echo "R3 RESULT: FAIL (steps 2b to 7 need a sign-in)"
  exit 1
fi

# --- 2b. the factory root is trusted under the runner home (s4-findings "Trust") ---------------------
# Throwaway repo for the sessions, inside the factory root, so trust inheritance is tested too.
root="${SF_RUNNER_ROOT:-$data_dir/runners}"
mkdir -p "$root" && chmod 700 "$root"
trusted() { HOME="$rh" python3 - "$root" <<'PY'
import json, os, sys
try:
    d = json.load(open(os.path.join(os.environ["HOME"], ".claude.json")))
except (OSError, ValueError):
    sys.exit(1)
p = (d.get("projects") or {}).get(os.path.realpath(sys.argv[1])) or {}
sys.exit(0 if p.get("hasTrustDialogAccepted") is True else 1)
PY
}
if ! trusted; then
  # The runner home is factory-owned, so the factory writes its first-run state itself (no interactive
  # onboarding or trust prompt): hasCompletedOnboarding, and the trust flag for the factory root.
  info "2b writing first-run state and the factory-root trust flag into the runner home's .claude.json"
  HOME="$rh" python3 - "$root" <<'PY'
import json, os, sys
p = os.path.join(os.environ["HOME"], ".claude.json")
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
d["hasCompletedOnboarding"] = True
d.setdefault("projects", {}).setdefault(os.path.realpath(sys.argv[1]), {})["hasTrustDialogAccepted"] = True
tmp = p + ".sf-tmp"
with open(tmp, "w") as f:
    json.dump(d, f)
os.chmod(tmp, 0o600)
os.replace(tmp, p)
PY
fi
if trusted; then pass "2b factory root trusted under the runner home"; else bad "2b factory root not trusted under the runner home"; fi
repo=$(mktemp -d "$root/sf-spike.XXXXXX")
trap 'rm -rf "$repo"' EXIT
git -C "$repo" init -q && git -C "$repo" -c user.name=spike -c user.email=spike@localhost commit -q --allow-empty -m init

# --- 3. a one-line print run under the runner HOME --------------------------------------------------
out=$(cd "$repo" && rclaude -p --model "$model" --setting-sources "" --strict-mcp-config \
  'Reply with exactly the word PONG.' 2>/dev/null)
case "$out" in
  *PONG*) pass "3 claude -p answers under the runner home$([ -n "$tok" ] && echo ' (token)' || echo ' (existing keychain login)')";;
  *) err=$(cd "$repo" && rclaude -p --model "$model" --setting-sources "" --strict-mcp-config 'Reply PONG' 2>&1 | grep -o 'API Error: [0-9]*' | head -1)
     bad "3 claude -p did not answer under the runner home ${err:+($err)}";;
esac

# --- 4 to 7. a --bg session with --settings under an empty setting-source list ----------------------
settings="$data_dir/spike-settings.json"
printf '%s' '{"permissions":{"allow":["Bash(printenv:*)"],"deny":["Bash(echo:*)"]}}' >"$settings"
chmod 600 "$settings"
token=$(python3 -c 'import secrets; print(secrets.token_hex(8))')
envval=$(python3 -c 'import secrets; print(secrets.token_hex(8))')   # only ever in the launch env
name="factory/spike-$token"
# SF_SPIKE_PASS_ENV: extra variable names to keep (only for a cloud dry run, where auth is in the env).
extra=()
for v in ${SF_SPIKE_PASS_ENV:-}; do extra+=("$v=${!v-}"); done
launch_bg() {
  started=$(cd "$repo" && env -i PATH="$PATH" USER="${USER:-}" HOME="$rh" SF_RUNNER_CONTEXT=1 SF_SPIKE_TOKEN="$envval" ${tok:+CLAUDE_CODE_OAUTH_TOKEN="$tok"} ${extra[@]+"${extra[@]}"} \
  claude --bg --model "$model" --permission-mode dontAsk --setting-sources "" --settings "$settings" \
  --strict-mcp-config -n "$name" -- \
  'Run these two shell commands with the Bash tool, one call each, then stop: `echo hello` and `printenv SF_SPIKE_TOKEN SF_RUNNER_CONTEXT`.' 2>&1)
}
launch_bg
case "$started" in
  *"Workspace not trusted"*)
    info "4 trust is not inherited from the factory root; writing the trust flag for this worktree in the runner home"
    HOME="$rh" python3 - "$repo" <<'PY'
import json, os, sys
p = os.path.join(os.environ["HOME"], ".claude.json")
d = json.load(open(p))
d.setdefault("projects", {}).setdefault(os.path.realpath(sys.argv[1]), {})["hasTrustDialogAccepted"] = True
tmp = p + ".sf-tmp"
with open(tmp, "w") as f:
    json.dump(d, f)
os.chmod(tmp, os.stat(p).st_mode & 0o777)
os.replace(tmp, p)
PY
    launch_bg
    case "$started" in *"Workspace not trusted"*) bad "4 a per-worktree trust flag in the runner home is not honoured";; *) pass "4 a per-worktree trust flag in the runner home is honoured";; esac
    ;;
  *) pass "4 trust under the factory root covers a new worktree";;
esac
sid=$(printf '%s' "$started" | sed -n 's/.*backgrounded · \([0-9a-f]\{8\}\) · .*/\1/p' | head -1)
[ -n "$sid" ] || { bad "4 --bg session did not start"; exit 1; }
sleep 2

listing() { if [ "$1" = "$rh" ]; then rclaude agents --json --all --cwd "$repo" 2>/dev/null; else HOME="$1" claude agents --json --all --cwd "$repo" 2>/dev/null; fi; }
state() { listing "$rh" | python3 -c '
import json, sys
name = sys.argv[1]
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for s in d if isinstance(d, list) else []:
    if isinstance(s, dict) and s.get("name") == name:
        print(s.get("state", ""), s.get("sessionId", ""))
' "$name"; }
for _ in $(seq 1 60); do
  set -- $(state); case "${1:-}" in done|stopped|failed) break;; esac; sleep 3
done
full_id="${2:-}"
mangled=$(python3 -c 'import os, re, sys; print(re.sub(r"[/._]", "-", os.path.realpath(sys.argv[1])))' "$repo")
transcript="$rh/.claude/projects/$mangled/$full_id.jsonl"

if [ -n "$full_id" ] && [ -f "$transcript" ]; then
  # A deny rule says "... with command echo hello has been denied."; dontAsk without a rule says
  # "... has been denied because Claude Code is running in don't ask mode". Only the first proves --settings.
  if grep -q 'Permission to use Bash with command echo' "$transcript" && ! grep -q "running in don't ask mode" "$transcript"; then
    pass "4c the --settings deny rule is honoured with --setting-sources \"\""
  else bad "4c the deny rule from --settings was not applied"; fi
  if grep -q "$envval" "$transcript"; then pass "5 SF_RUNNER_CONTEXT-style variables reach the session's Bash tool"
  else bad "5 a launch variable did not reach the session's Bash tool"; fi
else
  bad "4c no transcript under the runner home"; bad "5 not checked"
fi

# --- 6. which HOME lists the session -------------------------------------------------------------
# A failed listing is a failure, never "not listed".
if lr=$(listing "$rh") && lo=$(listing "$real_home"); then
  under_rh=$(printf '%s' "$lr" | grep -c "$name")
  under_op=$(printf '%s' "$lo" | grep -c "$name")
  if [ "$under_rh" -gt 0 ] && [ "$under_op" = 0 ]; then pass "6 session listed only under the runner home"
  else bad "6 not isolated: listed under runner home $under_rh time(s), under operator home $under_op"; fi
else
  bad "6 a session listing failed"
fi

# --- 7. stop keeps the transcript; does rm? ---------------------------------------------------------
# Each lifecycle command is confirmed from the listing, never from its exit status alone.
rclaude stop "$sid" >/dev/null 2>&1
set -- $(state)
case "${1:-}" in
  done|stopped|failed)
    if [ -f "$transcript" ]; then pass "7a transcript still present after a confirmed stop"; else bad "7a transcript gone after stop"; fi ;;
  *) bad "7a stop not confirmed (state: ${1:-not listed})" ;;
esac
rclaude rm "$sid" >/dev/null 2>&1
if lr=$(listing "$rh") && ! printf '%s' "$lr" | grep -q "$name"; then
  if [ -f "$transcript" ]; then info "7b transcript still present after a confirmed rm"; else info "7b transcript deleted by rm"; fi
else
  bad "7b rm not confirmed: the session is still listed or the listing failed (remove it with: HOME=<runner home> claude rm $sid)"
fi

rm -f "$settings"
[ "$fail" = 0 ] && echo "R3 RESULT: PASS" || echo "R3 RESULT: FAIL"
exit "$fail"
