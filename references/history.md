# History: fresh root, the archive remote, rewrites and dangling commits

Last updated: 2026-12-07 23:55 EDT

## §1 Choose

| History | Do |
|---|---|
| every commit already authored by the public identity, no attribution, no private text | keep it; arm and push |
| any commit by another identity, with attribution, or ever containing private text | **fresh root**: one parentless commit of the cleaned tree |
| clean except the last few unpushed commits' metadata | `publify repair` |
| a leak already pushed to a public repo | rewrite and force-push (§4), and accept the dangling window, or delete and recreate |

A fresh root beats rewriting in place: a rewrite leaves the old commits on any other remote and in GitHub's cache, and
`git filter-repo` is not needed.

## §2 Fresh root

```
publify fresh-root <repo> --from HEAD --branch public-root -m "<Project>: <one line about the project only>"
```

It runs `git commit-tree` on the ref's tree, as the public identity, dated now in UTC, and checks the tree is identical.
The message is project-only: no "initial import from", no internal names.

## §3 Remotes and branches (the order that works)

```
git remote rename origin archive                       # the private remote keeps the full history
git remote add origin https://github.com/<owner>/<public>.git
git branch -m main pre-public-main                     # NOT archive/main: ambiguous with remotes/archive/main
git branch --set-upstream-to=archive/main pre-public-main
git branch -m public-root main && git switch main
publify arm <repo> --public-remote https://github.com/<owner>/<public>.git --private-remote <archive url>
git push -u origin main
```

Worktrees on other branches: `git -C <wt> checkout -B <branch> main`, then `git -C <wt> branch --unset-upstream`.

## §4 Rewriting public history

> **Force-push is not erasure.** A `git push --force` updates the branch tip only. The old commits remain on the host
> and stay **fetchable by SHA** (GitHub: `/commit/<sha>`, `gh api repos/<o>/<r>/commits/<sha>`, `git fetch origin <sha>`)
> until the repository is **deleted and recreated**, or the host eventually GCs them (not guaranteed, not timely). If
> the old commit ever contained a secret, a neighbour SSID, a Team ID, or any other private string, treat the remote as
> still leaking until delete-and-recreate (or a confirmed host-side purge).

1. Check forks and stars first: `gh api repos/<o>/<r> --jq '"forks=\(.forks_count) stars=\(.stargazers_count)"'`.
   Forks keep the old commits for good.
2. Find each commit that carries the text: `git log --format=%h origin/main | while read h; do echo "$h $(git show $h:<file> | grep -ci '<text>')"; done`.
3. Recreate from the clean tree with `git commit-tree`, keeping the original UTC author date, then
   `git push --force-with-lease=main:<old> origin main`.
4. **Mandatory recoverability check** (do this after every rewrite, before calling the remote clean):
   ```bash
   OLD=<sha-before-rewrite>
   git fetch origin "$OLD"          # succeeds ⇒ still on the host
   git grep -n '<private-string>' "$OLD" --   # or: git show "$OLD:path/to/file"
   gh api repos/<o>/<r>/commits/$OLD --jq .sha
   ```
   If the fetch or API call succeeds and the private string is still in that tree, **delete the GitHub repo and
   recreate it** from the clean root, then push only the fresh root. Needs the `delete_repo` scope:
   `gh auth refresh -h github.com -u <login> -s delete_repo`. Alternatives (weaker): ask GitHub Support to purge; let it
   age out (owner's call — still a leak until then).
5. Record every dangling SHA and the recoverability-check result in the handoff.

## §5 Commit dates

Commits record the local zone offset, which says roughly where the author is. Armed clones record UTC (post-commit).
`git commit-tree`, rebases and cherry-picks bypass that; the push check warns and `publify repair` fixes them.
