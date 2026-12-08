# Leak taxonomy: what is private, where it hides, how it goes

Last updated: 2026-12-08 00:00 EDT

Read before the first scan of a project. Every kind below has reached a public repository unnoticed at least once.
"Found by" names the layer that catches it: **scan** (`publify scan`), **checks** (the git checks on commit and push),
**audit** (the fresh-agent read), **owner** (only the owner knows).

## §1 Authorship and AI attribution

| Where it hides | Found by | Fix |
|---|---|---|
| `Co-Authored-By: <AI> <noreply@...>`, `Claude-Session:`, "Generated with ..." lines in commit messages | scan (history), checks | fresh root for old history; `publify repair` for unpushed commits; commit-msg strips new ones |
| the same footer in PR, issue and release bodies | agent guard | rewrite the body; set the harness's attribution off (arm does this for Claude Code) |
| commit author or committer = a work address or another account | scan (history), checks | fresh root; repo-local identity (arm) |
| "built with / written by <AI tool>" in README, docs, comments, About text | scan, checks | delete; the project's tools are its dependencies, not its author |
| GitHub contributor list showing an AI account (it links `noreply@anthropic.com` co-authors) | `publify doctor --github` | only a fresh root removes it |
| local time zone in commit dates (locates the author) | checks (post-commit, push warns) | UTC; `publify repair` |

## §2 Agent and tool traces

| Where it hides | Fix |
|---|---|
| tracked `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `.cursorrules`, `.claude/`, `.codex/`, `.agents/` | untrack (`git rm --cached`), keep local (arm excludes them). Real developer content (build, layout, test commands) moves to a neutral `docs/DEVELOPING.md` |
| the **tracked `.gitignore`** naming tool folders (`.worktrees/`, `.claude/`, a video tool's output folder) | delete those lines; arm puts them in `.git/info/exclude` |
| plan, spec and handoff folders (`docs/superpowers/`, `docs/handoffs/`, `HANDOFF.md`) | keep outside the repo |
| "NORMATIVE", "builder", "contract for the X agent", "per the brief" in comments: multi-agent build language | rewrite as ordinary developer prose |
| references to documents that are not in the repo ("see CONTRACT.md §2", "plan decision 1C") | point at a file that ships, or delete |
| scratch or probe files left from the build | delete |
| `.DS_Store` (lists sibling file names), `*.log` build logs (absolute paths) | delete, exclude |

## §3 The owner's other worlds

| Kind | Example shapes | Found by |
|---|---|---|
| employer, company, clients, suppliers | an email domain on old commits; a company name in a code comment | scan (terms), checks |
| other projects, repos, products | a sibling repo's name, a private website repo's name | scan (folder names are harvested automatically), checks |
| internal systems and tools | the name of an internal classifier, a private skill name used as a verb in docs | terms, **owner** |
| people | a first name in a comment ("per X, make it wider"), a test user's name, an agent brief's "the owner" | terms (warn), audit |
| machines and accounts | host names, the macOS user name, account config folders | harvested automatically |
| analogies used to explain the idea | "it's like <famous brand> for <topic>" written into README copy | **owner**, audit. Add as a term the moment the owner says it |

## §4 Paths and environment

| Where it hides | Fix |
|---|---|
| `/Users/<name>/...`, `/home/<name>/`, `C:\\Users\\<name>` in source, docs, fixtures | relative paths, `~`-relative app-data paths, or `#filePath`-style source-relative lookups |
| **generated data carrying the generator's home path** (a JSON fixture with an absolute model path) | fix the generator *and* regenerate or edit its output |
| temp and scratch paths (`/private/tmp`, `/var/folders`, a session scratchpad) | delete; never reference a scratch file in a comment |
| hard-coded tool locations | make them overridable: `${VAR:-default}` |

## §5 Dev history and provenance

| Where it hides | Fix |
|---|---|
| phase codes (P1b, T3), "spike v3", "as decided in review", dates of internal decisions | plain section names; drop the dates unless they are data provenance ("measured on ...") |
| **user-facing strings** citing the source of an idea ("as the podcast describes") | rewrite the copy; these ship inside the app, not just in comments |
| the third-party material the project was inspired by (an episode, a talk) | credit it deliberately in a Credits section if the owner wants; otherwise remove |
| stale numbers from an earlier model or version | regenerate from the current one |

## §6 Credentials

Keys, tokens, private keys, `.env` files, credential JSON, `.netrc`. **Stop**, tell the owner, rotate. Removing a pushed
secret from the tree does not revoke it. The scan runs gitleaks when present plus its own patterns.

## §7 Binary assets

Metadata (location, author, camera serial, editing history with file paths), embedded strings, and **visible text**:
window titles, other apps, notifications, account names, file paths in a screenshot. `references/assets.md` has the
detail. Metadata is stripped with `publify strip-meta`; visible text needs a re-shoot or crop.

## §8 Network identifiers and “sample” data

Real Wi-Fi names, BSSIDs and MACs leak as often from *fixtures* as from docs. A neighbour’s SSID in a unit test
(`ESSID: MapleGuest`), an eero/router OUI paired with a household-looking name, a printer/IoT default (`HP-Print-…`,
`Ring-…`, `Sonos-…`), a guest network, or a “home” label next to a real MAC all identify a place or a person. Default
ISP names (`Fios-XXXX`, `ATT-WIFI-…`, `xfinitywifi`) can be fine as generic examples; a **unique** SSID is not.

| Where it hides | Found by | Fix |
|---|---|---|
| unit tests, `*_test.*`, `test/`, `tests/`, `__tests__/` | audit (read every fixture line) | replace with obviously fake names (`CafeWifi`, `Lab-Guest`, `AA:BB:CC:DD:EE:FF`) |
| mocks, demo transports, seed data, Storybook/preview props | audit | same; never paste a live scan into a fixture |
| comments that quote a “real” recon line | scan + audit | rewrite the example |
| screenshots / recordings of a live scan | OCR + eyes | re-shoot against synthetic demo data |
| “sample” configs, `.env.example` with a real SSID/BSSID | scan | use placeholders |

**Do not skip test files.** Treat fixtures as first-class publish content. A single grep for the owner’s own SSID will
miss a neighbour’s. Read every string literal in test/mock/demo code and ask: would this name or MAC identify a real
network near the owner?

## §9 What is fine

- The project's own names and the owner's public handle and noreply address.
- Real dependencies and credits: libraries, models, datasets, academic citations, even when they name an AI vendor. An
  AI product named as something the app *supports* (an API key field) is a reviewable mention, not attribution.
- Dated provenance of data ("measured 2026-10-28 on ..."), standard tool paths (`/Applications/Xcode.app`).

Record each acceptance as an allow entry with its reason in the handoff: `publify arm <repo> --allow "<phrase>"`.
