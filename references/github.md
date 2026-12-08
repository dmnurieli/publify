# GitHub: creating, pushing as the public account, presenting

Last updated: 2026-10-29 13:18 EDT

## §1 Create private, verify, then the owner publishes

```
T=$(gh auth token --user <login>)        # use the public account's token without switching the active account
GH_TOKEN=$T gh repo create <owner>/<name> --private --description "<project only>" --homepage <url>
```

Then push, then `publify verify`. Only then does the owner flip it public (Settings, or
`gh repo edit --visibility public --accept-visibility-change-consequences` on the owner's word). Hold any links (a
website button) until it is public, so they never 404.

## §2 Pushing as an account that is not the active one

Setting only `credential.<url>.username` fails without a terminal ("could not read Password"). `publify arm` with
`--gh-user` writes a path-scoped helper instead:

```
git config credential.https://github.com/<o>/<r>.git.helper ''
git config --add credential.https://github.com/<o>/<r>.git.helper '!f() { test "$1" = get && echo username=<login> && echo password=$(gh auth token --user <login>); }; f'
git config credential.useHttpPath true
```

Every other `gh` call for the repo: `GH_TOKEN=$(gh auth token --user <login>) gh ...`.

## §3 Collaborators

```
GH_TOKEN=$T gh api -X PUT repos/<o>/<r>/collaborators/<other> -f permission=push --silent
gh api user/repository_invitations --jq '.[]|select(.repository.full_name=="<o>/<r>")|.id' | xargs -I{} gh api -X PATCH user/repository_invitations/{} --silent
```

## §4 Presentation

- **Topics:** `GH_TOKEN=$T gh api -X PUT repos/<o>/<r>/topics -f 'names[]=a' -f 'names[]=b'`
- **Description and homepage:** set at creation, or `gh repo edit`. Check the text with `publify check-text` first.
- **Social preview:** no API. Make a 1280×640 PNG, strip its metadata, then upload it under Settings → General → Social preview.
- **LICENSE:** `gh api licenses/<spdx> --jq .body > LICENSE`, then fill the year and holder (the public handle or a
  name the owner chooses). The template line `[yyyy] [name of copyright owner]` must not ship.
- **README:** render it logged out (a private window, or headless Chrome on the public URL) and look at it.

## §5 Email privacy (protects web merges and edits)

Commits made on github.com (merge buttons, web edits) use the account's chosen email. On the public account, turn on
**Settings → Emails → Keep my email addresses private** and **Block command line pushes that expose my email**. Prefer
merging locally and pushing, so the checks see the merge commit.
