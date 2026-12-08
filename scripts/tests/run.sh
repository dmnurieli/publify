#!/usr/bin/env bash
# Hermetic tests for publify: temp state home, temp repos, fake HOME for the installer.
# Usage: bash scripts/tests/run.sh   (from the skill folder or anywhere)
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLI="$HERE/../publify"
T="$(mktemp -d "${TMPDIR:-/tmp}/publify-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export PUBLIFY_HOME="$T/state" PUBLIFY_BIN="$CLI"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$T/gitconfig"
printf '[init]\n\tdefaultBranch = main\n[user]\n\tname = Other Person\n\temail = other@corp.example\n' > "$T/gitconfig"
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
PASS=0; FAIL=0; FAILED=""
ok()   { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); FAILED="$FAILED\n  - $1"; printf '  FAIL %s\n' "$1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/       | /' | head -25; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }
P() { "$CLI" "$@"; }
NAME="Pub Author"; EMAIL="12345+pubauthor@users.noreply.github.com"

"$CLI" init >/dev/null
mkdir -p "$T/projects/zorblax-portal" "$T/projects/friday" "$T/projects/red" "$T/projects/pubrepo"
cat > "$PUBLIFY_HOME/config.json" <<EOF
{"harvest_dirs": ["$T/projects"], "harvest_skip": [], "machine_terms": false}
EOF
cat > "$PUBLIFY_HOME/terms.txt" <<'EOF'
block acmecorp
block word:Kwix
warn word:Jake
EOF

new_armed() {  # $1 dir name, extra arm args... -> echoes repo path
  local d="$T/$1"; shift
  git init -q "$d"
  P arm "$d" --name "$NAME" --email "$EMAIL" "$@" >/dev/null 2>&1 || { echo "ARM FAILED" >&2; }
  echo "$d"
}
jtool() { python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"PreToolUse","tool_name":sys.argv[1],"tool_input":{"command":sys.argv[2]},"cwd":sys.argv[3]}))' "$@"; }
guard() { jtool Bash "$1" "$2" | P guard --harness "${3:-claude}"; }
denied() { case "$1" in *'"deny"'*) return 0;; *) return 1;; esac; }

echo "publify tests (state: $PUBLIFY_HOME)"

# --- arm -------------------------------------------------------------------------------------------
R="$(new_armed arm-basic --public-remote "$T/pub-basic.git")"
check "arm sets core.hooksPath to the clone's own checks" \
  '[ "$(git -C "$R" config core.hooksPath)" = "$(cd "$R/.git" && pwd -P)/publify-hooks" ]'
check "arm writes executable checks" '[ -x "$R/.git/publify-hooks/pre-push" ] && [ -x "$R/.git/publify-hooks/commit-msg" ]'
check "arm sets the public identity" '[ "$(git -C "$R" config user.email)" = "$EMAIL" ]'
check "arm keeps agent files out of git" 'grep -qx "CLAUDE.md" "$R/.git/info/exclude" && grep -qx ".claude/" "$R/.git/info/exclude"'
check "arm turns Claude Code attribution off locally" 'grep -q "\"pr\": \"\"" "$R/.claude/settings.local.json"'
check "arm writes local agent notes" 'grep -q "publify:begin" "$R/CLAUDE.md"'
check "arm leaves the work tree clean" '[ -z "$(git -C "$R" status --porcelain)" ]' "$(git -C "$R" status --porcelain)"
check "status reports the clone intact" 'P status | grep -q "OK"'

# --- commit-msg ------------------------------------------------------------------------------------
echo one > "$R/a.txt"; git -C "$R" add a.txt
MSG="$(printf 'Add a\n\nCo-authored-by: Jane Human <jane@people.example>\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_123\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n')"
out="$(git -C "$R" commit -q -m "$MSG" 2>&1)"; body="$(git -C "$R" log -1 --format=%B)"
check "AI attribution lines are stripped, the commit lands" \
  '[ "$(git -C "$R" rev-list --count HEAD)" = 1 ] && ! printf "%s" "$body" | grep -qiE "anthropic|claude|generated with"' "$body"
check "a human co-author trailer survives" 'printf "%s" "$body" | grep -q "Jane Human"' "$body"
echo two > "$R/b.txt"; git -C "$R" add b.txt
out="$(git -C "$R" commit -q -m "Sync with the acmecorp backend" 2>&1)"; rc=$?
check "a commit message naming a private company is refused" '[ $rc -ne 0 ] && [ "$(git -C "$R" rev-list --count HEAD)" = 1 ]' "$out"
out="$(git -C "$R" commit -q -m "Built with Claude Code" 2>&1)"; rc=$?
check "an inline attribution phrase in the message is refused" '[ $rc -ne 0 ]' "$out"

# --- pre-commit ------------------------------------------------------------------------------------
git -C "$R" reset -q; rm -f "$R/b.txt"
echo 'see the zorblax-portal service' > "$R/c.txt"; git -C "$R" add c.txt
out="$(git -C "$R" commit -q -m "Add c" 2>&1)"; rc=$?
check "a staged line naming another private project (harvested folder) is refused" '[ $rc -ne 0 ]' "$out"
git -C "$R" reset -q; rm -f "$R/c.txt"
echo 'config lives in /Users/someone/projects/thing' > "$R/d.txt"; git -C "$R" add d.txt
out="$(git -C "$R" commit -q -m "Add d" 2>&1)"; rc=$?
check "a staged home-folder path is refused" '[ $rc -ne 0 ]' "$out"
git -C "$R" reset -q; rm -f "$R/d.txt"
echo 'thanks Jake for the idea' > "$R/e.txt"; git -C "$R" add e.txt
out="$(git -C "$R" commit -q -m "Add e" 2>&1)"; rc=$?
check "a warn-level name is reported but not refused" '[ $rc -eq 0 ] && printf "%s" "$out" | grep -q "review"' "$out"
echo "agent rules" > "$R/CLAUDE.md.tmp"; mkdir -p "$R/sub"; cp "$R/CLAUDE.md.tmp" "$R/sub/AGENTS.md"; rm "$R/CLAUDE.md.tmp"
git -C "$R" add -f sub/AGENTS.md
out="$(git -C "$R" commit -q -m "Add notes" 2>&1)"; rc=$?
check "a staged agent-instructions file is refused" '[ $rc -ne 0 ]' "$out"
git -C "$R" reset -q; rm -rf "$R/sub"
echo f > "$R/f.txt"; git -C "$R" add f.txt
out="$(GIT_AUTHOR_EMAIL=me@corp.example git -C "$R" commit -q -m "Add f" 2>&1)"; rc=$?
check "an author other than the public identity is refused" '[ $rc -ne 0 ]' "$out"
printf 'key = "AKIA%s"\n' "ABCDEFGHIJKLMNOP" > "$R/g.txt"; git -C "$R" add g.txt
out="$(git -C "$R" commit -q -m "Add g" 2>&1)"; rc=$?
check "a staged cloud credential is refused" '[ $rc -ne 0 ]' "$out"
git -C "$R" reset -q; rm -f "$R/g.txt"

# --- post-commit: UTC ------------------------------------------------------------------------------
git -C "$R" add f.txt
TZ=America/New_York git -C "$R" commit -q -m "Add f" 2>/dev/null
check "commit dates are recorded in UTC" '[ "$(git -C "$R" log -1 --format="%ad|%cd" --date=raw | grep -o "+0000" | wc -l | tr -d " ")" = 2 ]' \
  "$(git -C "$R" log -1 --format='%ad|%cd' --date=raw)"

# --- media metadata --------------------------------------------------------------------------------
if command -v exiftool >/dev/null; then
  python3 - "$R/pic.png" <<'PY'
import struct, zlib, sys
def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
raw = b"".join(b"\x00" + b"\xff\x00\x00" * 4 for _ in range(4))
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
open(sys.argv[1], "wb").write(png)
PY
  exiftool -q -overwrite_original -Artist="Jane Doe" -GPSLatitude=40.7 -GPSLatitudeRef=N "$R/pic.png" >/dev/null 2>&1
  git -C "$R" add pic.png
  out="$(git -C "$R" commit -q -m "Add picture" 2>&1)"; rc=$?
  check "an image carrying a name and a location is refused" '[ $rc -ne 0 ]' "$out"
  P strip-meta "$R/pic.png" >/dev/null 2>&1; git -C "$R" add pic.png
  out="$(git -C "$R" commit -q -m "Add picture" 2>&1)"; rc=$?
  check "after strip-meta the image commits" '[ $rc -eq 0 ]' "$out"
else
  echo "  skip media metadata (exiftool missing)"
fi

# --- pre-push --------------------------------------------------------------------------------------
git init -q --bare "$T/pub-basic.git"; git init -q --bare "$T/priv-basic.git"
git -C "$R" remote add origin "$T/pub-basic.git"; git -C "$R" remote add archive "$T/priv-basic.git"
P arm "$R" --private-remote "$T/priv-basic.git" >/dev/null 2>&1
out="$(git -C "$R" push -q origin main 2>&1)"; rc=$?
check "a clean branch pushes to the public remote" '[ $rc -eq 0 ]' "$out"
TREE="$(git -C "$R" rev-parse HEAD^{tree})"
BADC="$(cd "$R" && GIT_AUTHOR_NAME=Someone GIT_AUTHOR_EMAIL=someone@corp.example GIT_COMMITTER_NAME=Someone GIT_COMMITTER_EMAIL=someone@corp.example \
  git commit-tree "$TREE" -p HEAD -m "$(printf 'Tweak\n\nCo-Authored-By: Claude <noreply@anthropic.com>')")"
git -C "$R" update-ref refs/heads/main "$BADC"
out="$(git -C "$R" push -q origin main 2>&1)"; rc=$?
check "a commit made around the hooks (other author + trailer) cannot reach the public remote" '[ $rc -ne 0 ]' "$out"
out="$(git -C "$R" push -q archive main 2>&1)"; rc=$?
check "the same commit may go to the private archive remote" '[ $rc -eq 0 ]' "$out"
P repair "$R" >/dev/null 2>&1
out="$(git -C "$R" push -q origin main 2>&1)"; rc=$?
check "publify repair rewrites it (identity, UTC, no trailer) and the push goes through" '[ $rc -eq 0 ]' "$out"
check "the public remote's commits are all the public identity" \
  '[ "$(git -C "$T/pub-basic.git" log --format="%ae%n%ce" main | sort -u)" = "$EMAIL" ]'
check "no attribution reached the public remote" '! git -C "$T/pub-basic.git" log --format=%B main | grep -qi "co-authored-by: claude"'
echo 'the acmecorp key' > "$R/h.txt"; git -C "$R" add h.txt; git -C "$R" commit -q --no-verify -m "Add h" 2>/dev/null
git -C "$R" rm -q h.txt; git -C "$R" commit -q -m "Remove h" 2>/dev/null
out="$(git -C "$R" push -q origin main 2>&1)"; rc=$?
check "text added then removed is still refused (it would be readable in history)" '[ $rc -ne 0 ]' "$out"
git -C "$R" reset -q --hard origin/main

# --- chaining and fail-closed ----------------------------------------------------------------------
C="$T/chain"; git init -q "$C"
printf '#!/bin/sh\ntouch "%s/pre-commit-ran"\n' "$T" > "$C/.git/hooks/pre-commit"; chmod +x "$C/.git/hooks/pre-commit"
printf '#!/bin/sh\ntouch "%s/post-checkout-ran"\n' "$T" > "$C/.git/hooks/post-checkout"; chmod +x "$C/.git/hooks/post-checkout"
P arm "$C" --name "$NAME" --email "$EMAIL" --public-remote "$T/pub-chain.git" >/dev/null 2>&1
echo x > "$C/x"; git -C "$C" add x; git -C "$C" commit -q -m "Add x" 2>/dev/null
check "the clone's own earlier pre-commit hook still runs" '[ -f "$T/pre-commit-ran" ]'
git -C "$C" checkout -q -b side 2>/dev/null
check "hooks publify does not handle pass through to the earlier ones" '[ -f "$T/post-checkout-ran" ]'
PUBLIFY_BIN=/nonexistent/publify P arm "$C" >/dev/null 2>&1
echo y > "$C/y"; git -C "$C" add y
out="$(PATH=/usr/bin:/bin git -C "$C" commit -q -m "Add y" 2>&1)"; rc=$?
check "with the tool missing the checks fail closed" '[ $rc -ne 0 ] && printf "%s" "$out" | grep -q "cannot run"' "$out"
P arm "$C" >/dev/null 2>&1
P disarm "$C" >/dev/null 2>&1
check "disarm restores the clone's own hooks folder" '[ -z "$(git -C "$C" config --local core.hooksPath)" ] && ! P status | grep -q chain'

# --- fresh-root ------------------------------------------------------------------------------------
TZ=America/New_York P fresh-root "$R" --from HEAD --branch public-root -m "Project: first public commit" >/dev/null 2>&1
check "fresh-root makes one parentless commit with the same tree, as the public identity, in UTC" \
  '[ -z "$(git -C "$R" log -1 --format=%P public-root)" ] && [ "$(git -C "$R" rev-parse public-root^{tree})" = "$(git -C "$R" rev-parse HEAD^{tree})" ] && [ "$(git -C "$R" log -1 --format=%ae public-root)" = "$EMAIL" ] && git -C "$R" log -1 --format=%ad --date=raw public-root | grep -q "+0000"'

# --- agent guard -----------------------------------------------------------------------------------
G="$(new_armed guarded --public-remote https://github.com/pubowner/pubrepo.git)"
check "guard: --no-verify is refused" 'denied "$(guard "git commit --no-verify -m x" "$G")"'
check "guard: -nm (short no-verify) is refused" 'denied "$(guard "git commit -nm x" "$G")"'
check "guard: a core.hooksPath override is refused" 'denied "$(guard "git -c core.hooksPath=/dev/null commit -m x" "$G")"'
check "guard: changing core.hooksPath is refused" 'denied "$(guard "git config core.hooksPath /tmp/x" "$G")"'
check "guard: reading core.hooksPath is allowed" '! denied "$(guard "git config --get core.hooksPath" "$G")"'
check "guard: a different user.email is refused" 'denied "$(guard "git config user.email me@corp.example" "$G")"'
check "guard: GIT_AUTHOR_EMAIL for someone else is refused" 'denied "$(guard "GIT_AUTHOR_EMAIL=x@corp.example git commit -m y" "$G")"'
check "guard: a cd into the repo is followed" 'denied "$(guard "cd $G && git commit --no-verify -m x" "/")"'
check "guard: an ordinary commit is allowed, with a reminder" \
  'o="$(guard "git commit -m ok" "$G")"; ! denied "$o" && printf "%s" "$o" | grep -q additionalContext'
check "guard: commands outside armed repos are left alone" '[ -z "$(guard "git commit --no-verify -m x" "$T")" ]'
check "guard: rm of the checks folder is refused" 'denied "$(guard "rm -rf .git/publify-hooks" "$G")"'
git -C "$G" config core.hooksPath /tmp/elsewhere
check "guard: a push from a clone whose checks were switched off is refused" 'denied "$(guard "git push origin main" "$G")"'
P arm "$G" >/dev/null 2>&1
check "guard: a PR body with the Claude Code footer is refused" \
  'denied "$(guard "gh pr create --title t --body \"Fix\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\"" "$G")"'
check "guard: a PR body from a heredoc naming a private company is refused" \
  'denied "$(guard "gh pr create --title t --body \"\$(cat <<'"'"'EOF'"'"'
Ports the acmecorp importer
EOF
)\"" "$G")"'
echo "Moves the zorblax-portal client" > "$T/body.md"
check "guard: a --body-file naming a private project is refused" 'denied "$(guard "gh pr create -t t --body-file $T/body.md" "$G")"'
check "guard: --repo owner/name is matched from anywhere" 'denied "$(guard "gh issue create -R pubowner/pubrepo -t x -b \"see acmecorp\"" "/")"'
check "guard: a clean PR is allowed" '! denied "$(guard "gh pr create --title Fix --body \"Fixes the parser\"" "$G")"'
check "guard: gh for other repositories is left alone" '[ -z "$(guard "gh pr create -R someone/else -b acmecorp" "/")" ]'
mcp() { python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"PreToolUse","tool_name":sys.argv[1],"tool_input":json.loads(sys.argv[2]),"cwd":"/"}))' "$1" "$2" | P guard --harness claude; }
J1='{"owner":"pubowner","repo":"pubrepo","branch":"main","files":[],"message":"x"}'
J2='{"owner":"pubowner","repo":"pubrepo","title":"t","body":"Generated with Claude Code"}'
J3='{"owner":"pubowner","repo":"pubrepo","title":"t","body":"Fixes the parser"}'
o1="$(mcp mcp__plugin_github_github__push_files "$J1")"
o2="$(mcp mcp__plugin_github_github__create_pull_request "$J2")"
o3="$(mcp mcp__plugin_github_github__create_pull_request "$J3")"
check "guard: MCP push_files to a published repo is refused" 'denied "$o1"' "$o1"
check "guard: MCP create_pull_request with attribution is refused" 'denied "$o2"' "$o2"
check "guard: MCP create_pull_request with a clean body is allowed" '[ -z "$o3" ]' "$o3"
check "guard (codex): deny uses the PreToolUse decision shape" 'guard "git commit --no-verify -m x" "$G" codex | grep -q "permissionDecisionReason"'
agy() { python3 -c 'import json,sys; print(json.dumps({"toolCall":{"name":"run_command","args":{"CommandLine":sys.argv[1],"Cwd":sys.argv[2]}},"workspacePaths":[sys.argv[2]]}))' "$1" "$2" | P guard --harness agy; }
check "guard (antigravity): deny uses decision/reason" 'agy "git commit --no-verify -m x" "$G" | grep -q "\"decision\": \"deny\""'
check "guard (antigravity): no opinion prints nothing (Antigravity reads {} as a deny)" '[ -z "$(agy "git status" "$T")" ] && [ -z "$(agy "ls -la" "$G")" ]'
sess() { python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"SessionStart","source":"startup","cwd":sys.argv[1]}))' "$1" | P guard --harness "${2:-claude}" --event session; }
check "session start inside an armed repo carries the rules" 'sess "$G" | grep -q "additionalContext"'
check "session start elsewhere says nothing" '[ -z "$(sess "$T")" ]'
check "session start (antigravity) injects a system message" 'sess "$G" agy | grep -q injectSteps'
U="$T/unarmed-clone"; git init -q "$U"; git -C "$U" remote add origin https://github.com/pubowner/pubrepo.git
check "guard: a commit in an unarmed clone of a published repo is refused" 'denied "$(guard "git commit -m x" "$U")"'
check "arm --adopt arms that clone with the same settings" \
  'P arm "$U" --adopt pubrepo >/dev/null 2>&1 && [ "$(git -C "$U" config user.email)" = "$EMAIL" ] && ! denied "$(guard "git commit -m x" "$U")"'

# --- review regressions (each fails if its fix is undone) ---------------------------------------
V="$(new_armed review --public-remote "$T/pub-review.git")"; git init -q --bare "$T/pub-review.git"
git -C "$V" remote add origin "$T/pub-review.git"
echo base > "$V/base.txt"; git -C "$V" add base.txt; git -C "$V" commit -q -m "Base" 2>/dev/null; git -C "$V" push -q origin main 2>/dev/null
# H1 + L14: post-commit must not change a commit's contents, and must not re-run the clone's own post-commit
printf '#!/bin/sh\necho x >> "%s/postcommit-count"\n' "$T" > "$T/pc-hook"; chmod +x "$T/pc-hook"
mkdir -p "$V/.git/hooks"; cp "$T/pc-hook" "$V/.git/hooks/post-commit"; P arm "$V" >/dev/null 2>&1
echo b > "$V/b.txt"; echo c > "$V/c.txt"; git -C "$V" add b.txt c.txt
TZ=America/New_York git -C "$V" commit -q -m "Add only b" -- b.txt 2>/dev/null
check "a pathspec commit keeps only its own files after the UTC rewrite" \
  '[ "$(git -C "$V" show --name-only --format= HEAD)" = "b.txt" ] && git -C "$V" diff --cached --name-only | grep -qx c.txt' \
  "$(git -C "$V" show --name-only --format= HEAD)"
check "the UTC rewrite still happens" 'git -C "$V" log -1 --format="%ad %cd" --date=raw | grep -q "+0000.*+0000"'
check "the clone's own post-commit runs once per commit" '[ "$(wc -l < "$T/postcommit-count" | tr -d " ")" = 1 ]' "$(cat "$T/postcommit-count")"
git -C "$V" reset -q; rm -f "$V/c.txt"
# H2: long heredoc commands are fast, and heredoc bodies are data, not commands
LONG="$(python3 -c 'print("cat > notes.md <<'"'"'EOF'"'"'\n" + "\n".join("line %d with git words" % i for i in range(1500)) + "\nEOF")')"
t0=$(python3 -c 'import time; print(time.time())'); o="$(guard "$LONG" "$G")"; t1=$(python3 -c 'import time; print(time.time())')
check "a 1500-line heredoc command is checked in under 3 seconds" 'python3 -c "import sys; sys.exit(0 if $t1-$t0 < 3 else 1)"' "took $(python3 -c "print(round($t1-$t0,2))")s"
DOC=$'cat > CONTRIBUTING.md <<\'EOF\'\nNever run git commit --no-verify -m wip here.\nEOF'
check "a heredoc body that mentions --no-verify is not a command" '! denied "$(guard "$DOC" "$G")"'
# H3
check "--config-env core.hooksPath is refused" 'denied "$(guard "git --config-env=core.hooksPath=HOME push origin main" "$G")"'
check "exported GIT_CONFIG_* carried to a later git is refused" \
  'denied "$(guard "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/tmp; git push" "$G")"'
check "an exported identity carried to a later commit is refused" 'denied "$(guard "export GIT_AUTHOR_EMAIL=x@corp.example; git commit -m y" "$G")"'
# H4
check "a line continuation before --no-verify is refused" 'denied "$(guard $'"'"'git commit \\\n  --no-verify \\\n  -m x'"'"' "$G")"'
check "# inside a word does not hide the rest of the line" 'denied "$(guard "git commit -m fix#12 --no-verify" "$G")"'
check "# inside a word in an earlier command does not hide the next one" 'denied "$(guard "echo see#1; git -c core.hooksPath=/dev/null push" "$G")"'
# M5
check "an abbreviated --no-verify is refused" 'denied "$(guard "git push --no-verif origin main" "$G")" && denied "$(guard "git commit --no-v -m x" "$G")"'
# M6
PRH=$'gh pr create --title t --body-file - <<\'EOF\'\nFix\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nEOF'
check "a heredoc PR body with attribution is refused even through --body-file -" 'denied "$(guard "$PRH" "$G")"'
PRC=$'cd . && gh pr create --title t --body-file - <<EOF\nby <noreply@anthropic.com>\nEOF'
check "a short cd target cannot erase text from the check" 'denied "$(guard "$PRC" "$G")"'
# M7
echo 'the acmecorp leak' > "$V/leak.txt"; git -C "$V" add leak.txt; git -C "$V" commit -q --no-verify -m "Add" 2>/dev/null
git -C "$V" update-ref refs/remotes/origin/main HEAD
out="$(git -C "$V" push -q origin main 2>&1)"; rc=$?
check "a forged remote-tracking ref does not exempt commits from the push check" '[ $rc -ne 0 ]' "$out"
git -C "$V" reset -q --hard HEAD~1; git -C "$V" update-ref refs/remotes/origin/main HEAD
# M8
printf 'ok\n++ internal acmecorp note\n' > "$V/pp.txt"; git -C "$V" add pp.txt
out="$(git -C "$V" commit -q -m "Add pp" 2>&1)"; rc=$?
check "an added line beginning with ++ is still checked" '[ $rc -ne 0 ]' "$out"
git -C "$V" reset -q; rm -f "$V/pp.txt"
# M9
for c in "git config user.email" "git config --local user.email" "git config get user.email" "git config core.hooksPath" "git config get core.hooksPath"; do
  check "read-only '$c' is allowed" '! denied "$(guard "$c" "$G")"'
done
# M10
check "cd \$(git rev-parse --show-toplevel) is followed" 'denied "$(guard "cd \"\$(git rev-parse --show-toplevel)\" && git commit --no-verify -m wip" "$G")"'
check "git -C \$PWD is followed" 'denied "$(guard "git -C \"\$PWD\" commit --no-verify -m x" "$G")"'
check "cd - is followed" 'denied "$(guard "cd ~ && cd - && git commit --no-verify -m x" "$G")"'
check "pushd/popd is followed" 'denied "$(guard "pushd /tmp && popd && git commit --no-verify -m x" "$G")"'
check "an unknowable directory is treated as published" 'denied "$(guard "cd \"\$SOMEWHERE\" && git push --no-verify" "/")"'
# M11
for c in "bash -c 'git commit --no-verify -m x'" "sh -c \"git -c core.hooksPath=/dev/null push\"" "eval git commit --no-verify -m x" \
         "command -p git commit --no-verify -m x" "env -u FOO git commit --no-verify -m x" "nice git commit --no-verify -m x" \
         "timeout 60 git commit --no-verify -m x" "GIT commit --no-verify -m x" "echo \$(git commit --no-verify -m x)" \
         "git config alias.ci 'commit --no-verify'" "printf x > .git/publify-hooks/pre-push" "echo x >> .git/config" \
         "git config --remove-section core" "git -c include.path=/tmp/x commit -m y" "install -m 755 x .git/publify-hooks/pre-push"; do
  check "refused: $c" 'denied "$(guard "$c" "$G")"'
done
git -C "$G" config alias.ci "commit --no-verify"
check "an alias that expands to --no-verify is refused when used" 'denied "$(guard "git ci -m x" "$G")"'
git -C "$G" config --unset alias.ci
echo "Ports the acmecorp importer" > "$T/body2.md"
check "gh --body \"\$(cat file)\" reads the file" 'denied "$(guard "gh pr create -t t --body \"\$(cat $T/body2.md)\"" "$G")"'
check "GH_REPO selects the published repository" 'denied "$(guard "GH_REPO=pubowner/pubrepo gh pr create -t t -b acmecorp" "/")"'
# M12
echo m > "$V/m.txt"; git -C "$V" add m.txt
out="$(git -C "$V" commit -q -m fix -m "#acmecorp ticket" 2>&1)"; rc=$?
check "a '#'-led private name in a -m message is refused" '[ $rc -ne 0 ]' "$out"
git -C "$V" commit -q -m fix -m "#Co-Authored-By: Claude <noreply@anthropic.com>" 2>/dev/null
check "a '#'-led attribution line is stripped" '! git -C "$V" log -1 --format=%B | grep -qi anthropic' "$(git -C "$V" log -1 --format=%B)"
# L15: absolute gh path goes through the launcher's fast path
o="$(python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"/opt/homebrew/bin/gh pr create -R pubowner/pubrepo --body \"Fix for acmecorp\""},"cwd":"/"}))' | "$CLI" guard --harness claude)"
check "an absolute gh path is not skipped by the launcher" 'denied "$o"' "$o"
# L16
B="$(printf 'acmecorp secret\n' | git -C "$V" hash-object -w --stdin)"; git -C "$V" tag blobtag "$B"
out="$(git -C "$V" push -q origin blobtag 2>&1)"; rc=$?
check "a tag pointing at a blob is checked" '[ $rc -ne 0 ]' "$out"
# L17
python3 -c 'print("M" + "0 0L1 1" * 20000 + "a@b")' > "$T/long.txt"
t0=$(python3 -c 'import time; print(time.time())'); P check-text "$T/long.txt" >/dev/null 2>&1; t1=$(python3 -c 'import time; print(time.time())')
check "a 140 KB single-line file is checked in under 3 seconds" 'python3 -c "import sys; sys.exit(0 if $t1-$t0 < 3 else 1)"'
# L18
check "a JSON string on stdin fails open silently" '[ -z "$(printf "\"git\"" | P guard --harness claude)" ]'
# L19
out="$(P repair "$V" --range HEAD~2..HEAD~1 2>&1)"; rc=$?
check "repair --range that excludes HEAD says nothing changed" '[ $rc -ne 0 ] && printf "%s" "$out" | grep -q "Nothing changed"' "$out"
# L20
mkdir -p "$T/notrepo"; out="$(cd "$V" && P fresh-root "$T/notrepo" --from HEAD --branch fr-x -m x 2>&1)"; rc=$?
check "fresh-root on a folder that is not a repo writes nothing" '[ $rc -ne 0 ] && ! git -C "$V" rev-parse -q --verify fr-x >/dev/null' "$out"
# L21
check "git commit -uno is not mistaken for --no-verify" '! denied "$(guard "git commit -uno -m x" "$G")"'
check "copying .git/config elsewhere is allowed" '! denied "$(guard "cp .git/config /tmp/bak" "$G")"'

# --- scan ------------------------------------------------------------------------------------------
S="$T/scanme"; mkdir -p "$S/.claude" "$S/docs"; git init -q "$S"
echo "# Thing" > "$S/README.md"; echo "Built with Claude Code" >> "$S/README.md"
echo "path: /Users/someone/x" > "$S/docs/notes.md"; echo "uses the acmecorp API" >> "$S/docs/notes.md"
echo "we can call OpenAI here" > "$S/docs/ai.md"; echo '{}' > "$S/.claude/settings.json"; : > "$S/.DS_Store"
printf '.claude/\nnode_modules/\n' > "$S/.gitignore"
git -C "$S" add -A >/dev/null; GIT_AUTHOR_NAME=Dev GIT_AUTHOR_EMAIL=dev@corp.example GIT_COMMITTER_NAME=Dev GIT_COMMITTER_EMAIL=dev@corp.example git -C "$S" commit -q -m "init" 2>/dev/null
out="$(P scan "$S" --no-ocr 2>&1)"; rc=$?
check "scan exits non-zero when something must be fixed" '[ $rc -ne 0 ]' "$out"
for k in "ai-attribution" "private-path" "private-name" "ai-vendor-mention" "file" "gitignore-names-tooling" "history:identity"; do
  check "scan reports $k" 'printf "%s" "$out" | grep -q "$k"' "$out"
done
check "ordinary-word folder names are not harvested (no noise on 'red')" '[ -z "$(P terms | grep -iE "^(block|warn) +(word:)?(red|friday) ")" ]'
check "check-text refuses attribution prose" '! printf "Built with Claude Code\n" | P check-text - >/dev/null 2>&1'
P arm "$G" --term "pubowner-secret-app" >/dev/null 2>&1
check "an allowed handle does not hide a longer private name that contains it" \
  '! printf "see the pubowner-secret-app repo\n" | P check-text --repo "$G" - >/dev/null 2>&1 && printf "clone github.com/pubowner/pubrepo\n" | P check-text --repo "$G" - >/dev/null 2>&1'

# --- install (fake HOME) ---------------------------------------------------------------------------
H="$T/home"; mkdir -p "$H/.claude/projects" "$H/.claude-acct2/projects" "$H/.claude-other" "$H/.codex" "$H/.gemini/config" "$H/.local/bin"
echo '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"/x/keep.sh"}]}]}}' > "$H/.claude/settings.json"
echo '{}' > "$H/.claude-acct2/settings.json"; echo '{"x":1}' > "$H/.claude-other/settings.json"
: > "$H/.codex/config.toml"; echo '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"/x/keep.sh"}]}]}}' > "$H/.codex/hooks.json"
out="$(HOME="$H" PUBLIFY_BIN= "$CLI" install 2>&1)"
check "install registers the guard in each Claude account" 'grep -q "guard --harness claude" "$H/.claude/settings.json" && grep -q "guard --harness claude" "$H/.claude-acct2/settings.json"' "$out"
check "install keeps the existing hooks" 'grep -q "/x/keep.sh" "$H/.claude/settings.json" && grep -q "/x/keep.sh" "$H/.codex/hooks.json"'
check "install leaves non-Claude settings files alone" '! grep -q publify "$H/.claude-other/settings.json"'
check "install registers the guard for Codex, after the existing groups" \
  'python3 -c "import json,sys; d=json.load(open(sys.argv[1])); g=d[\"hooks\"][\"PreToolUse\"]; sys.exit(0 if \"keep\" in g[0][\"hooks\"][0][\"command\"] and \"publify\" in g[-1][\"hooks\"][0][\"command\"] else 1)" "$H/.codex/hooks.json"'
check "install registers the guard for Antigravity" 'grep -q "guard --harness agy" "$H/.gemini/config/hooks.json"'
check "install links the launcher" '[ -L "$H/.local/bin/publify" ]'
out2="$(HOME="$H" PUBLIFY_BIN= "$CLI" install 2>&1)"
check "install is idempotent" '! printf "%s" "$out2" | grep -q "installed in"' "$out2"
python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); g=d["hooks"]["PreToolUse"]; g[1]["hooks"][0]["timeout"]=99; g.append({"matcher":"Bash","hooks":[{"type":"command","command":"/x/later.sh"}]}); json.dump(d,open(p,"w"))' "$H/.codex/hooks.json"
HOME="$H" "$CLI" install >/dev/null 2>&1
check "reinstall keeps every Codex group at its index (trust keys include it)" \
  'python3 -c "import json,sys; g=json.load(open(sys.argv[1]))[\"hooks\"][\"PreToolUse\"]; c=[x[\"hooks\"][0][\"command\"] for x in g]; sys.exit(0 if c[0]==\"/x/keep.sh\" and \"publify\" in c[1] and \"publify\" in c[2] and c[3]==\"/x/later.sh\" and g[1][\"hooks\"][0][\"timeout\"]==15 else 1)" "$H/.codex/hooks.json"' \
  "$(cat "$H/.codex/hooks.json")"
HOME="$H" "$CLI" uninstall >/dev/null 2>&1
check "uninstall removes only the guard" '! grep -q publify "$H/.claude/settings.json" && grep -q "/x/keep.sh" "$H/.claude/settings.json" && ! grep -q publify "$H/.gemini/config/hooks.json"'

echo
echo "publify tests: $PASS passed, $FAIL failed"
[ $FAIL -eq 0 ] || { printf "failed:$FAILED\n"; exit 1; }
