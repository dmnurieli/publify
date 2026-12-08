---
name: publify
description: 'Use when a project, repo, skill, stack or set of assets is going public or being shared outside: "publify this", "open source it", "scrub it before I share it", "make it look like only I wrote it", "remove the Claude or Codex co-author", "strip authorship", "clean the history", "push this to a public repo"; or when work continues in a repository that is already published.'
---
# publify

Last updated: 2026-12-07 23:55 EDT

Two jobs, one tool (`scripts/publify`, linked as `~/.local/bin/publify`):

- **Publish once.** A private working project becomes a public one that shows only the project, authored only by the owner.
- **Guard forever.** Once a clone is *armed*, every later commit, push, pull request, issue and release is checked, whether it comes from Claude Code, Codex, Antigravity or a terminal. Nothing about the arming lives in the repository.

**The rule.** The public tree, its whole history and everything said on the platform carry only this project. Leaks come in these kinds:
- other companies and brands;
- the owner's other projects, tools and skills;
- people;
- machines and accounts;
- home and temp paths;
- agent files and AI attribution;
- plans, handoffs and dev history;
- credentials;
- metadata inside images, video and documents;
- text visible inside screenshots and recordings;
- the comparisons the owner used to *explain* the idea.

Where each kind hides, with the move that fixes it: `references/leak-taxonomy.md` (read before the first scan of a project).

## Posture

- **The tool does the mechanics.** Never hand-roll a scrubber or a hook. `publify <command> --help` documents each command.
- **Nothing about publify enters the repository.** State lives in the machine-local state home (`publify doctor` prints it). The checks live in the clone's `.git/`. Agent notes go in excluded local files. A tracked file that mentions the protection is itself a leak.
- **Grep finds names; meaning needs a reader.** A scan is followed by a **multi-pass** cold audit by a fresh agent
  (`assets/prompts/cold-audit.md`): several deliberate category hunts (people, other projects, network IDs & fixtures,
  paths, media, history/recoverability). Test fixtures are not skipped. Anything written after the audit is read again.
- **Private first.** The public repository is created private and verified from a fresh clone. It becomes public only on the owner's word.
- **Dirty history means a fresh root.** The old remote becomes the private archive, which keeps the real history.
  A force-push does **not** erase old commits on the host — they stay fetchable by SHA until delete-and-recreate
  (or eventual GC). Verify recoverability after every rewrite (`references/history.md`).
- **A refusal is fixed, never bypassed.** The guard refuses `--no-verify`, `core.hooksPath` and identity overrides, edits to the checks, and GitHub MCP file pushes.
- **A found credential stops the work.** Tell the owner and rotate it. Deleting it from the tree does not un-leak a pushed secret.
- **The public identity is GitHub's noreply address**, in the form `<id>+<login>@users.noreply.github.com`, never a work address. All dates are UTC.

## Publish once

Copy this checklist into your response and tick it. A skipped step stays listed with its reason.

```
publify:
- [ ] 0  Orient: `date`; `publify doctor`. Guard missing → `publify install`.
- [ ] 1  Ask the owner (AskUserQuestion) only what is not already stated:
         - the public name and account;
         - the licence and its copyright holder;
         - what stays private (a website repo, data, assets);
         - whether to publish from a fresh root (the default when any history predates this decision).
- [ ] 2  Capture facts outside the repo:
         - remotes and HEAD;
         - every identity in history (git log --format='%an <%ae>' | sort | uniq -c);
         - gh accounts (gh auth status);
         - the account id (gh api users/<login> --jq .id).
- [ ] 3  Terms: run `publify terms` and confirm the owner's companies, people, systems and machines are in force (the state home's terms.txt).
         Anything the owner named only to explain the idea is added as a repo term at step 4.
- [ ] 4  Arm the working clone; commits are checked from here on:
         publify arm <repo> --name <login> --email <noreply> --public-remote https://github.com/<owner>/<name>.git
           --private-remote <current origin url> [--term <x>]... [--allow <public phrase>]...
- [ ] 5  Scan and read the whole report: `publify scan <repo>`. It covers tracked files, history, metadata, text inside images and video, and secrets.
- [ ] 6  Fix by kind (moves in references/leak-taxonomy.md):
         - rewrite to project-only wording;
         - untrack agent files and move their real developer content to docs/DEVELOPING.md;
         - move tool names from the tracked .gitignore to the exclude list;
         - fix generators together with their outputs;
         - `publify strip-meta`; re-shoot screenshots; fill the LICENSE holder.
- [ ] 7  Re-scan until there is nothing to fix; judge every review line.
- [ ] 8  Cold audit (MULTI-PASS): export with `git archive HEAD | tar -x -C <dir>`, then give a fresh agent
         assets/prompts/cold-audit.md plus `publify terms --repo <repo>`. Run **several** passes, each hunting a
         different category (people; other projects/companies; network IDs & test fixtures; paths/accounts;
         metadata & text-in-media; history/recoverability). Fixture/mock/demo/test files are first-class — read them
         line-by-line. Fix findings; re-audit what changed. A single pass commonly misses things.
- [ ] 9  Public history: `publify fresh-root <repo> --from HEAD --branch public-root -m "<project-only message>"`.
         Remote and branch moves: references/history.md.
- [ ] 10 Create the repo private and push: references/github.md (non-active gh account, collaborator, description, topics).
- [ ] 11 Verify what the world will see:
         - `publify verify <repo> --build '<build or test command>'`;
         - `publify doctor <repo> --github` (the only contributor is the owner);
         - view the README logged out;
         - **recoverability:** if history was rewritten, `git fetch origin <old-sha>` / `gh api …/commits/<old-sha>`
           and grep the old tree for the removed private strings (references/history.md §4). If still present,
           delete-and-recreate the remote — do not ship with dangling recoverable commits.
- [ ] 12 The owner makes it public, or tells you to. Then update links (website, profiles).
- [ ] 13 Record a dated handoff in the owner's records, never in the repo, with the residue:
         - commits still reachable by URL;
         - manual steps left (social preview);
         - each allow-list entry and why.
```

## Guard forever

| Layer | Runs for | Refuses |
|---|---|---|
| **Git checks** (`.git/publify-hooks`, via `core.hooksPath`) | every commit and push, by any tool, harness or person. If the tool is missing they fail closed | **commit-msg:** strips AI attribution lines and refuses private names.<br>**pre-commit:** refuses another author, agent or secret files, private names, paths and credentials in added lines, and identifying metadata.<br>**pre-push** (public or unknown remotes): refuses any outgoing commit with another identity, attribution, or a private name in its message or diff (even one removed later), metadata, or text visible in images and video.<br>**post-commit:** records dates in UTC. |
| **Agent guard** (every Claude Code account, every Codex home, Antigravity; `publify install`) | every shell call and GitHub MCP call. Fails open, because git is the backstop | `--no-verify`; hooks and identity overrides; `PUBLIFY_*` variables; edits to the checks; a push with the checks switched off; PR, issue, release and API text with attribution or private names; MCP file pushes; commits in an unarmed clone of a published repo. It also tells the session the rules at start and at each commit. |
| **Claude Code setting** (`.claude/settings.local.json`, excluded) | Claude Code in that clone | stops Claude writing attribution in the first place |

Codex runs a new hook only after one approval inside Codex; the git checks cover it until then. Per-harness wiring and limits are in `references/enforcement.md`.

**Another clone** of a published repo (another Mac, a fresh clone) needs `publify arm <path> --adopt <slug>`. The guard refuses commits there until it is armed.

## When a check refuses

| Refusal | Fix |
|---|---|
| a private name or path in a line | rewrite the line. Never allow-list a real private name |
| a public word that matches by accident | `publify arm <repo> --allow "<exact phrase>"`, or demote the term to `warn` in terms.txt |
| identity, attribution or time zone on unpushed commits | `publify repair` (rewrites metadata only; content is untouched) |
| private text in an earlier unpushed commit | squash it away (`git rebase -i`) or `publify fresh-root`: history is public too |
| metadata in a file | `publify strip-meta <file>` |
| text visible in an image or video | re-shoot, crop or blur. Metadata stripping does not touch pixels |
| "checks cannot run" | `publify install`, then `publify arm <repo>` |

## Quick reference

| Do | Run |
|---|---|
| health of tools, harness hooks and armed clones | `publify doctor [repo] [--github]` |
| guard every harness on this machine | `publify install` / `publify uninstall` |
| full audit of a tree or repo | `publify scan <path> [--worktree] [--json f]` |
| check prose before committing or posting it | `publify check-text --repo <repo> <file>` |
| arm, re-arm or adopt a clone | `publify arm <repo> ...` / `--adopt <slug>` |
| armed clones and their integrity | `publify status` |
| clean single root commit | `publify fresh-root <repo> --from <ref> --branch <b> -m <msg>` |
| fix unpushed commit metadata | `publify repair [repo] [--dry-run]` |
| audit the public result | `publify verify <repo or url> [--build <cmd>]` |
| private terms in force | `publify terms [--repo <repo>]` |
| run the tests | `bash scripts/tests/run.sh` |

## Shelves

| File | Answers |
|---|---|
| `references/leak-taxonomy.md` | every kind of leak, where it hides, how it is found and fixed |
| `references/history.md` | fresh root vs rewrite, the archive remote, force-push and dangling commits |
| `references/github.md` | private-first creation, pushing as a non-active account, collaborators, metadata, email privacy |
| `references/enforcement.md` | the layers per harness, what each can and cannot stop, how to prove they work |
| `references/assets.md` | images, GIFs, video, audio, PDFs, fonts and music: metadata, visible text, licences |
| `references/pitfalls.md` | shell and git traps met in real publications |
| `assets/prompts/cold-audit.md` | the brief for the fresh-agent audit |
