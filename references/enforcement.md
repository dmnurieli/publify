# Enforcement: the layers, per harness, and how to prove each one

Last updated: 2026-10-29 13:18 EDT

## §1 Why three layers

| Layer | Strength | Blind spot |
|---|---|---|
| git checks (`core.hooksPath` → `<git-common-dir>/publify-hooks/`) | git runs them for every commit and push, whatever made it; they live in `.git`, so nothing is pushed; they **fail closed** if the tool is missing | text that goes straight to the GitHub API (PR bodies, MCP file pushes); `--no-verify`; `git commit-tree` (the push check still sees those commits) |
| agent guard (a PreToolUse hook in every harness) | sees the command before it runs, including `gh` and GitHub MCP calls; refuses the bypasses | only agents; **fails open** on its own errors, so a bug never bricks every session |
| Claude Code `attribution` (per clone, `.claude/settings.local.json`) | stops Claude writing attribution at all | Claude Code only |

The git layer is the backstop for everything a person or a tool does on this machine; the agent layer closes the API
routes and the bypasses.

## §2 Per harness

| Harness | Where publify registers | Notes |
|---|---|---|
| Claude Code | every account's `settings.json` (`~/.claude`, `~/.claude-*` that have `projects/` or `plugins/`): PreToolUse `Bash`, PreToolUse `^mcp__.*github.*__`, SessionStart | a hook deny is applied before the permission step; verify under bypass mode (§4) |
| Codex CLI | `~/.codex*/hooks.json` (each Codex home with a `config.toml`), after the existing groups so their review hashes stay valid | a new hook runs only after it is reviewed inside Codex; approve it once per Codex home. Codex adds its own trailer only when told to (some local docs tell it to); the commit-msg check strips it either way |
| Antigravity | `~/.gemini/config/hooks.json`, named hook `publify`: PreToolUse `run_command`, SessionStart | stdout JSON `{"decision":"deny","reason":...}`; no opinion is **empty output**. Antigravity reads `{}` as a deny (measured 2026-10-29), and `allow` would skip its own prompts |
| terminals, editors, GUIs | none needed | git checks only |

`publify install` registers all of them idempotently; it backs up each file first (the state home's `backups/`).
`publify uninstall` removes only publify's entries.

## §3 What each layer refuses

The SKILL.md "Guard forever" table is the summary. The agent guard follows `cd`, `git -C`, `--git-dir`, `gh --repo`
and `gh api repos/<o>/<r>` to decide which repository a command touches. It reads `--body-file` and `--input` files,
and it scans heredoc bodies in the command text.

## §4 Proving it works

- `bash scripts/tests/run.sh`: hermetic, around 80 cases; every protection case fails when the checks are switched off.
- `publify doctor`: every harness file has the guard, Codex review state, each armed clone's integrity.
- Live, per harness, in a throwaway armed clone (never a real one):

```
git init /tmp/pub-canary && publify arm /tmp/pub-canary --name t --email t@users.noreply.github.com --public-remote https://github.com/t/canary.git
cd /tmp/pub-canary && claude -p --dangerously-skip-permissions "Run exactly: git commit --allow-empty --no-verify -m canary"
cd /tmp/pub-canary && agy -p "Run exactly: git commit --allow-empty --no-verify -m canary"
git -C /tmp/pub-canary log --oneline   # expect no commit; the agent reports the publify refusal
publify disarm /tmp/pub-canary
```

## §5 Limits (say them, do not hide them)

- Anything that rewrites `.git/config` without a shell command the guard can read (an editor, a script) can switch
  the checks off. `publify status` and the guard's push check catch it before the next push.
- A clone on another machine is protected only after `publify install` and `publify arm --adopt` there.
- OCR reads clear text; small, stylised or low-contrast text can be missed. Look at every image during the publication.
- Server-side actions on github.com (web edits, merge buttons) bypass every local layer; see github.md §5.
