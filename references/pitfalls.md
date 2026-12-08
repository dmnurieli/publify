# Pitfalls met in real publications

Last updated: 2026-10-29 13:18 EDT

- **zsh globbing breaks grep filters:** `grep --include=*.swift` fails with "no matches found". Quote the glob
  (`--include='*.swift'`) or run inside `bash -c '...'`.
- **`git add -A -- . ':!CLAUDE.md'` fails** once CLAUDE.md is in the exclude list ("paths are ignored"). Plain
  `git add -A` is right.
- **`git branch -m main archive/main` fails** after `git remote rename origin archive` (ambiguous with
  `remotes/archive/main`). Use `pre-public-main`.
- **Pushing as a non-active gh account** with only a credential username fails non-interactively; use the path-scoped
  helper (github.md §2).
- **`git commit-tree` records the local zone** unless `GIT_AUTHOR_DATE`/`GIT_COMMITTER_DATE` say `+0000`
  (`publify fresh-root` does).
- **The tracked `.gitignore` is part of the publication.** Tool folder names in it leak the workflow.
- **User-facing strings leak too:** lesson text, UI labels, error messages; not only comments.
- **Generated files inherit their generator's environment:** fix both.
- **Late additions skip the audit:** graphics and README copy written after the cold audit are exactly where leaks get
  through. Re-audit the diff since the audit.
- **The owner's explanations are not copy:** a comparison used to describe the vision ("like <brand> for <topic>") reads
  as a claim and names a third party. Add it as a term when it is said.
- **A fresh-clone build check that was interrupted proves nothing:** re-run it until it finishes.
- **Agent briefs carry the rules:** every builder agent working on a published repo gets the rule in its brief ("tracked
  files name only this project; no attribution trailers"). Arming also writes it into the local agent notes.
