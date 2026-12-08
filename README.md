# publify

Publish a project as **one public author**, then keep it that way.

`publify` has two jobs:

1. **Publish once.** Take a private working tree and produce a public repository
   that shows only *this* project — no AI co-author trailers, no traces of your
   other companies / projects / people / machines / home paths, and no
   identifying metadata inside images, video, or documents.
2. **Guard forever.** Once a clone is *armed*, every later commit, push, pull
   request, issue, and release is checked — whether it came from Claude Code,
   Codex, Antigravity, or a plain terminal. Nothing about the protection lives
   *in* the repository.

Aimed at anyone open-sourcing a project for the first time (or cleaning one up
before sharing it).

> State (your private terms list, armed-clone registry, backups) lives in a
> machine-local directory (`~/.config/publify` by default, or `$PUBLIFY_HOME`).
> **Never commit that state into a project.**

## Install

```bash
git clone https://github.com/dmnurieli/publify
cd publify

# Optional: link the CLI
mkdir -p ~/.local/bin
ln -sf "$(pwd)/scripts/publify" ~/.local/bin/publify
export PATH="$HOME/.local/bin:$PATH"

# Register agent guards (Claude Code / Codex / Antigravity) on this machine
publify install

# Health check
publify doctor
```

Needs `git` and `python3` (3.8+). Uses `gh`, `exiftool`, `tesseract`, `ffmpeg`,
`pdftotext`, `gitleaks`, and `qpdf` when present (`publify doctor` lists them).

## Use it more than once (running the audit)

For maximum efficacy, run publify’s scan and cold audit **several times**. Each
pass should deliberately hunt a *different* category of leaks — a single pass
commonly misses things (real Wi-Fi names hiding in unit-test fixtures are a
classic example).

Suggested passes:

| Pass | Hunt for |
|---|---|
| 1 | People & accounts (names, emails, handles, machine/host names) |
| 2 | Other projects & companies (sibling repos, employers, analogy brands) |
| 3 | **Network identifiers & fixtures** — every `test`/`mock`/`demo`/`sample` file line-by-line; SSIDs, BSSIDs, MACs |
| 4 | Paths & environment (`/Users/...`, absolute tool paths, generator outputs) |
| 5 | Metadata & media (exiftool/strings; OCR + eyes on every image/frame) |
| 6 | History & recoverability — after any rewrite, fetch the *old* SHA from the remote and grep it; a force-push is **not** erasure |

Fixture and mock files are first-class publish content — do not skip them as
“just tests.” Full checklist: [`SKILL.md`](SKILL.md). Taxonomy:
[`references/leak-taxonomy.md`](references/leak-taxonomy.md). History /
delete-and-recreate: [`references/history.md`](references/history.md).

## Quick start — publish once

```text
publify:
- [ ] publify doctor
- [ ] Decide the public name, licence, and what stays private
- [ ] publify terms          # fill ~/.config/publify/terms.txt with YOUR private names
- [ ] publify arm <repo> --name <login> --email <id>+<login>@users.noreply.github.com \
        --public-remote https://github.com/<owner>/<name>.git
- [ ] publify scan <repo>    # fix every finding
- [ ] Cold audit MULTI-PASS (assets/prompts/cold-audit.md) — several category hunts
- [ ] publify fresh-root <repo> --from HEAD --branch public-root -m "<project-only message>"
- [ ] Create the GitHub repo PRIVATE, push, publify verify
- [ ] If you rewrote history: prove old SHAs are gone (or delete-and-recreate the remote)
- [ ] YOU flip it public when ready
```

## Commands

| Command | Does |
|---|---|
| `scan` | Full audit of a tree or repo (tracked files, history, metadata, OCR, secrets) |
| `arm` / `--adopt` | Arm a clone so every commit/push is checked |
| `install` / `uninstall` | Wire (or remove) agent guards on this machine |
| `fresh-root` | One clean parentless commit of the current tree |
| `verify` | Audit what the world will see (fresh clone + optional build) |
| `strip-meta` | Strip identifying metadata from images/video/docs |
| `check-text` | Check prose before you commit or post it |
| `repair` | Fix unpushed commit identity / attribution / timezone |
| `doctor` | Tooling + armed-clone health (`--github` checks contributors) |
| `terms` | Print the private terms currently in force |

`publify <command> --help` documents each one.

## Layout

```
publify/
  SKILL.md                 publish-once checklist + guard forever
  scripts/publify          CLI launcher
  scripts/publify.py       implementation (stdlib only)
  scripts/tests/run.sh     hermetic tests
  references/              leak taxonomy, history, GitHub, enforcement, assets, pitfalls
  assets/prompts/          cold-audit brief for a fresh reader
```

## Tests

```bash
bash scripts/tests/run.sh
```

## License

Apache-2.0. See `LICENSE`.
