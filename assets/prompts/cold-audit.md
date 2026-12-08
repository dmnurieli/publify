# Cold audit brief (give to a fresh agent; append the private terms list)

You are auditing a source tree before it is published as a public open-source repository. The tree is at: {TREE}
({N} files: {ONE LINE ABOUT THE PROJECT}). It is a `git archive` export: only what will be published.

**Run this audit more than once.** A single pass commonly misses things. Prefer several passes, each deliberately
hunting a different category (see “Multi-pass method” below). Do not stop after the first clean-looking read.

The rule for publication: the repository may contain only things about THIS project ({PROJECT NAMES}). Find anything
that is not, in particular:
- names of companies, brands or businesses other than the project's own and its legitimate dependencies and credits
  ({ALLOWED CREDITS}); academic citations are fine;
- personal names, emails, user names, machine or host names, home-directory paths (/Users/..., /home/...), temp or scratch
  paths, internal tool or skill names, references to private documents or plans that are not in the tree;
- any trace of an AI coding assistant authoring the code: assistant names used as authors, co-author trailers, prompts,
  session ids, agent-instruction files, multi-agent build language ("NORMATIVE", "the builder", "contract for the agent");
  a product the app merely supports (an API provider) is fine;
- secrets: API keys, tokens, credentials, private URLs;
- **network identifiers:** SSIDs (including neighbour / guest / “home” names), BSSIDs, MACs, printer/IoT/router default
  names (eero, Sonos, Ring, HP-Print, Fios-XXXX when paired with a unique household token). Unique SSIDs in *test
  fixtures, mocks, demo data, sample configs, and comments that quote a recon line* are findings — do not dismiss them
  as “just tests”;
- dev-history leftovers that only make sense to the original author: "spike", "per the owner", "as decided", phase codes,
  references to an inspiration source (a podcast, a talk) inside code or user-facing text, stale numbers from older versions;
- metadata inside binary files (images, PDFs, video): EXIF/XMP/comment fields, embedded paths;
- in every image and a few frames of every animation (LOOK at them): personal information, other apps, notifications,
  account names, window titles, file paths, live scan tables showing real SSIDs.

The owner's private terms (anything matching these is a finding even inside a longer word): {TERMS}

## Multi-pass method (required)

Do **at least** these focused passes (separate reads; do not merge into one skim):
1. **People & accounts** — names, emails, handles, machine/host names.
2. **Other projects & companies** — sibling repos, employers, brands used only as analogy.
3. **Network identifiers & fixtures** — every `test`/`mock`/`demo`/`fixture`/`sample` file line-by-line; every SSID,
   BSSID, MAC, SoftAP name; screenshots of scan UIs.
4. **Paths & environment** — `/Users/...`, `/home/...`, absolute tool paths, generator outputs carrying home paths.
5. **Metadata & media** — exiftool/strings on binaries; OCR + eyes on every image/frame.
6. **History & recoverability** (when auditing a git repo, not only the archive): confirm a single clean root; after any
   rewrite, `git fetch` the *old* SHA from the remote and grep it — if removed content is still there, the remote must
   be deleted and recreated (a force-push is not enough).

Also: inventory every file; run keyword greps (quote globs, or use bash -c in zsh); read every document in full; extract
every comment line and every string literal of 28+ characters into files and read them all; enumerate the keys and
values of generated data files; check lock files for non-registry sources; check the LICENSE holder and any dates. Do
not rely on a keyword grep alone: read for meaning. Do not modify anything.

Return: a list of findings, each with file:line, the exact text, why it is a problem, and a suggested replacement. Then
a short list of borderline items you judged acceptable and why. If a category has nothing, say so. State which passes
you ran.
