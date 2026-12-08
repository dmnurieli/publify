#!/usr/bin/env python3
"""publify: publish a project under one public identity, then keep every later commit,
push, pull request, issue and release clean of AI attribution and private references.

Single file, standard library only, Python 3.8+. Run it through the `publify` launcher;
`publify --help` lists the commands, `publify <command> --help` their options.
"""
import argparse
import datetime
import getpass
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import zipfile

VERSION = "1.0.0"
HOME = os.path.expanduser("~")
# Prefer ~/.config/publify (override with PUBLIFY_HOME). A legacy ~/"_system"/publify dir is also accepted if present.
_LEGACY_STATE = os.path.join(HOME, "_system", "publify")
DEFAULT_STATE = _LEGACY_STATE if os.path.isdir(_LEGACY_STATE) else os.path.join(HOME, ".config", "publify")
STATE = os.path.abspath(os.path.expanduser(os.environ.get("PUBLIFY_HOME") or DEFAULT_STATE))
# Folders whose names are harvested as private "other project" terms. Override via config if needed.
DEFAULT_HARVEST = ["~/projects"]
REG_DIR = os.path.join(STATE, "registry")
SCRIPT = os.path.realpath(__file__)
SCRIPTS_DIR = os.path.dirname(SCRIPT)
SKILL_DIR = os.path.dirname(SCRIPTS_DIR)
ZERO = "0" * 40
HOOKS_DIRNAME = "publify-hooks"
OWN_HOOKS = ("commit-msg", "pre-commit", "pre-merge-commit", "pre-push", "post-commit")
STD_HOOKS = ("applypatch-msg", "pre-applypatch", "post-applypatch", "prepare-commit-msg",
             "pre-rebase", "post-checkout", "post-merge", "post-rewrite", "pre-auto-gc",
             "push-to-checkout", "sendemail-validate", "reference-transaction", "fsmonitor-watchman",
             "post-index-change")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".aiff"}
ZIPDOC_EXT = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".pages", ".numbers", ".key"}
PDF_EXT = {".pdf"}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT | ZIPDOC_EXT | PDF_EXT
OCR_EXT = IMAGE_EXT | VIDEO_EXT
_REG_CACHE = None
_GD_CACHE = {}
_UNARMED_CACHE = {}


# ----------------------------------------------------------------------------- small helpers

def eprint(*a):
    print(*a, file=sys.stderr)


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp():
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")


def run(cmd, cwd=None, data=None, env=None, timeout=120):
    try:
        p = subprocess.run(cmd, cwd=cwd, input=data, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, b"", str(e).encode()


def runs(cmd, cwd=None, data=None, env=None, timeout=120):
    if isinstance(data, str):
        data = data.encode()
    rc, out, err = run(cmd, cwd=cwd, data=data, env=env, timeout=timeout)
    return rc, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def git(args, cwd, **kw):
    return runs(["git", "-c", "core.quotePath=false"] + list(args), cwd=cwd, **kw)


def have(tool):
    return shutil.which(tool) is not None


def read_text(p, limit=None):
    with open(p, "rb") as f:
        b = f.read() if limit is None else f.read(limit)
    return b.decode("utf-8", "replace")


def write_atomic(path, text):
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    if os.path.exists(path):
        try:
            os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
        except OSError:
            pass
    os.replace(tmp, path)


def sha8(s):
    return hashlib.sha256(s.encode()).hexdigest()[:8]


def cli_path():
    """The launcher the git hook shims and harness hooks call."""
    env = os.environ.get("PUBLIFY_BIN")
    if env:
        return os.path.abspath(env)
    local = os.path.join(HOME, ".local", "bin", "publify")
    if os.path.exists(local):
        return local
    return os.path.join(SCRIPTS_DIR, "publify")


# ----------------------------------------------------------------------------- git repository facts

def git_dirs(path):
    """(toplevel, common git dir) for a path inside a work tree, else (None, None). Cached per process."""
    if not path:
        return None, None
    if path in _GD_CACHE:
        return _GD_CACHE[path]
    _GD_CACHE[path] = res = _git_dirs(path)
    return res


def _git_dirs(path):
    p = os.path.expanduser(path)
    while p and not os.path.isdir(p):
        np = os.path.dirname(p)
        if np == p:
            return None, None
        p = np
    rc, out, _ = git(["rev-parse", "--show-toplevel", "--git-common-dir"], p, timeout=10)
    if rc != 0:
        return None, None
    lines = out.strip().splitlines()
    if len(lines) < 2:
        return None, None
    cd = lines[1]
    if not os.path.isabs(cd):
        cd = os.path.join(p, cd)
    return os.path.realpath(lines[0]), os.path.realpath(cd)


def git_dir(path):
    rc, out, _ = git(["rev-parse", "--absolute-git-dir"], path, timeout=10)
    return out.strip() if rc == 0 else None


def remotes(path):
    rc, out, _ = git(["config", "--get-regexp", r"^remote\..*\.url$"], path, timeout=10)
    res = {}
    if rc == 0:
        for line in out.splitlines():
            k, _, v = line.partition(" ")
            res[k[len("remote."):-len(".url")]] = v.strip()
    return res


def norm_remote(url):
    u = (url or "").strip()
    if not u:
        return ""
    u = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", u)
    u = re.sub(r"^[^@/]+@", "", u)
    u = re.sub(r"^([^/:]+):(?!\d)", r"\1/", u)
    u = re.sub(r":\d+/", "/", u)
    u = re.sub(r"\.git/?$", "", u).rstrip("/")
    return u.lower()


def remote_slug(norm):
    """owner/name of a normalized remote (github.com/owner/name -> owner/name)."""
    parts = [p for p in norm.split("/") if p]
    return "/".join(parts[-2:]) if len(parts) >= 2 else norm


def parse_ident(s):
    m = re.match(r"^(.*?)\s*<([^>]*)>", s or "")
    return (m.group(1).strip(), m.group(2).strip()) if m else ((s or "").strip(), "")


# ----------------------------------------------------------------------------- registry

def reg_entries():
    global _REG_CACHE
    if _REG_CACHE is not None:
        return _REG_CACHE
    out = []
    if os.path.isdir(REG_DIR):
        for n in sorted(os.listdir(REG_DIR)):
            if not n.endswith(".json"):
                continue
            p = os.path.join(REG_DIR, n)
            try:
                with open(p, encoding="utf-8") as f:
                    e = json.load(f)
                e["_file"] = p
                out.append(e)
            except (OSError, ValueError):
                pass
    _REG_CACHE = out
    return out


def entry_for_common(cd):
    if not cd:
        return None
    for e in reg_entries():
        if os.path.realpath(e.get("git_common_dir", "")) == cd:
            return e
    return None


def entry_for_dir(path):
    top, cd = git_dirs(path)
    return (entry_for_common(cd), top, cd)


def entries_for_remote(norm):
    return [e for e in reg_entries() if norm and norm in e.get("public_remotes", [])]


def entries_for_slug(slug):
    slug = (slug or "").lower().strip("/")
    if slug.endswith(".git"):
        slug = slug[:-4]
    return [e for e in reg_entries()
            if any(remote_slug(r) == slug for r in e.get("public_remotes", []))]


def save_entry(e):
    e = dict(e)
    e.pop("_file", None)
    fn = "%s@%s.json" % (re.sub(r"[^A-Za-z0-9._-]", "-", e["slug"]), sha8(e["git_common_dir"]))
    write_atomic(os.path.join(REG_DIR, fn), json.dumps(e, indent=2, sort_keys=True) + "\n")
    global _REG_CACHE
    _REG_CACHE = None
    return os.path.join(REG_DIR, fn)


def load_config():
    p = os.path.join(STATE, "config.json")
    cfg = {"harvest_dirs": list(DEFAULT_HARVEST), "harvest_skip": [], "machine_terms": True,
           "private_paths": [], "tooling_dirs": [], "tooling_prefixes": []}
    try:
        with open(p, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


# ----------------------------------------------------------------------------- rules: what counts as a leak

AI_TOOL = (r"(?:claude(?:[ -]code)?|anthropic|openai(?: codex)?|codex(?: cli)?|github copilot|copilot|"
           r"chat ?gpt|gemini(?: cli| code assist)?|antigravity|cursor(?: ai)?|devin|aider|windsurf|"
           r"jules|tabnine|cody|amazon q|(?:an? )?ai (?:coding )?(?:assistant|agent|pair[- ]programmer)s?|"
           r"coding (?:assistant|agent)s?)")
ATTRIB_LINE = [  # whole lines a commit message loses automatically
    re.compile(r"(?i)^[\s#]*co-?authored-?by:.*(claude|anthropic|openai|codex|copilot|chatgpt|gemini|"
               r"cursor|devin|aider|windsurf|jules|noreply@anthropic|noreply@openai|\[bot\])"),
    re.compile(r"(?i)^[\s#]*claude-session:"),
    re.compile(r"(?i)^.*\bgenerated (?:with|by|using|via) \[?" + AI_TOOL),
    re.compile(r"(?i)^[\s#]*<?https?://claude\.ai/code/\S*>?\s*$"),
]
ATTRIB_ANY = [  # attribution anywhere in text
    re.compile(r"(?i)co-?authored-?by:.*(claude|anthropic|openai|codex|copilot|chatgpt|gemini|cursor|"
               r"devin|aider|windsurf|jules|noreply@anthropic|noreply@openai)"),
    re.compile(r"(?i)claude-session:"),
    re.compile(r"(?i)claude\.ai/code\b"),
    re.compile(r"(?i)claude\.com/claude-code"),
    re.compile(r"(?i)noreply@(anthropic|openai)\.com"),
    re.compile(r"(?i)\bgenerated (?:with|by|using|via) \[?" + AI_TOOL + r"\b"),
    re.compile(r"(?i)\b(?:written|authored|co-?authored|created|built|made|coded|developed|produced|"
               r"drafted|assisted|implemented|pair-programmed) (?:with|by|using|via|alongside) "
               r"(?:the help of |help from |assistance from )?" + AI_TOOL + r"\b"),
]
VENDOR = re.compile(r"(?i)\b(claude|anthropic|openai|codex|copilot|chatgpt|gemini|antigravity|windsurf|aider)\b")
SECRETS = [
    ("aws-key", "block", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", "block", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})\b")),
    ("anthropic-key", "block", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai-key", "block", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}")),
    ("slack-token", "block", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google-key", "block", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("hf-token", "block", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("stripe-key", "block", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("private-key", "block", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("jwt", "warn", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("assigned-secret", "warn", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\b"
        r"\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']")),
]
PATHS = [
    re.compile(r"/Users/(?!Shared\b|you\b|your\b|username\b|user\b|name\b|me\b|example\b|USER\b|<|\$|\{|\*|\.\.\.)"
               r"[A-Za-z0-9._-]+"),
    re.compile(r"/home/(?!user\b|username\b|you\b|runner\b|ubuntu\b|example\b|<|\$|\{|\*|\.\.\.)[a-z_][a-z0-9_.-]*/"),
    re.compile(r"(?i)\b[A-Z]:\\{1,2}Users\\{1,2}(?!Public\b|<|%|\$|USERNAME\b|you\b)[A-Za-z0-9._-]+"),
    re.compile(r"/private/(?:tmp|var)/[A-Za-z0-9]"),
    re.compile(r"/var/folders/[A-Za-z0-9_+-]{2}/"),
    re.compile(r"~/(?:\.claude[A-Za-z0-9_-]*|\.codex[A-Za-z0-9_-]*|\.gemini|\.agents|\.cursor|\.aider)\b"),
    re.compile(r"\.claude-[a-z0-9]+/"),
]
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
EMAIL_OK = re.compile(r"(?i)@(example\.(com|org|net)|localhost\b|test\b|invalid\b|.*\.example$)|^noreply@|^no-reply@|"
                      r"^git@github\.com$|^[^@]+@users\.noreply\.github\.com$")
DEV_HISTORY = re.compile(
    r"(?i:\b(spike|as discussed|we decided|per the owner|the owner said|hand-?off|normative|ceo[- ]plan|"
    r"scratch ?pad|subagent|sub-agent|worktree|session id)\b|\(owner\b)|\bP[0-9][a-c]?\b(?![\w-])")
TOOLING_NAMES = {"claude.md": "agent instructions", "claude.local.md": "agent instructions",
                 "agents.md": "agent instructions", "gemini.md": "agent instructions",
                 ".cursorrules": "agent instructions", ".windsurfrules": "agent instructions",
                 ".clinerules": "agent instructions", ".aider.conf.yml": "agent tool settings",
                 ".aiderignore": "agent tool settings", "copilot-instructions.md": "agent instructions",
                 ".ds_store": "Finder metadata (lists file names)", "thumbs.db": "Explorer metadata",
                 "handoff.md": "session handoff notes"}
TOOLING_DIRS = {".claude", ".cursor", ".codex", ".gemini", ".agents", ".playwright-mcp", ".superpowers",
                ".worktrees", ".aider", ".windsurf", ".continue", ".cline"}
TOOLING_PREFIX = ("docs/superpowers/", "docs/handoffs/")
SECRET_FILE = re.compile(r"(?i)(^|/)(\.env(\.(?!example$|sample$|template$|dist$|defaults$)[^/]+)?|"
                         r"id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|[^/]+\.(pem|p12|pfx|keystore|jks|mobileprovision)|"
                         r"credentials\.json|service[-_]account[^/]*\.json|\.netrc|\.git-credentials)$")
WARN_FILE = re.compile(r"(?i)(^|/)(\.npmrc|\.pypirc|\.vercel/|\.netlify/|\.idea/|[^/]+\.log$)")
STOP = {"bin", "tmp", "temp", "src", "lib", "docs", "doc", "build", "dist", "test", "tests", "archive",
        "old", "new", "misc", "notes", "scripts", "tools", "data", "assets", "backup", "backups",
        "node_modules", "vendor", "public", "private", "shared", "work", "projects", "personal",
        "downloads", "desktop", "documents", "library", "media", "images", "code", "repos", "publify"}
_DICT = None


def english_words():
    global _DICT
    if _DICT is None:
        _DICT = set()
        for p in ("/usr/share/dict/words", "/usr/dict/words"):
            if os.path.isfile(p):
                with open(p, encoding="utf-8", errors="replace") as f:
                    _DICT = {w.strip().lower() for w in f if w.strip()}
                break
    return _DICT


def term_regex(term):
    t = term.strip()
    if t.startswith("re:"):
        return re.compile(t[3:], re.I)
    word = False
    if t.startswith("word:"):
        t, word = t[5:], True
    esc = re.escape(t).replace(r"\ ", r"[\s_-]?") if " " in t else re.escape(t)
    if word or len(t) <= 4:
        return re.compile(r"(?<![A-Za-z0-9])" + esc + r"(?![A-Za-z0-9])", re.I)
    return re.compile(esc, re.I)


def label_of(term):
    for p in ("re:", "word:"):
        if term.startswith(p):
            return term[len(p):]
    return term


def read_terms_file(path):
    res = []
    if not os.path.isfile(path):
        return res
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[0] in ("block", "warn"):
                res.append((parts[0], parts[1].strip()))
            else:
                res.append(("block", line))
    return res


def read_list_file(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]


def machine_names():
    names = set()
    try:
        u = getpass.getuser()
        if u:
            names.add(u)
    except Exception:
        pass
    try:
        h = socket.gethostname().split(".")[0]
        if h:
            names.add(h)
    except Exception:
        pass
    if sys.platform == "darwin" and have("scutil"):
        for k in ("ComputerName", "LocalHostName", "HostName"):
            rc, out, _ = runs(["scutil", "--get", k], timeout=5)
            if rc == 0 and out.strip():
                names.add(out.strip())
    return {n for n in names if len(n) >= 4 and n.lower() not in ("root", "localhost", "admin", "user")}


def harvest(self_names):
    """Names of the owner's other projects and of this machine: private by default."""
    cfg = load_config()
    words = english_words()
    skip = {s.lower() for s in cfg.get("harvest_skip", [])} | STOP | {s.lower() for s in self_names}
    out, seen = [], set()
    for d in cfg.get("harvest_dirs", []):
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            low = n.lower()
            if n.startswith(".") or low in skip or low in seen or not os.path.isdir(os.path.join(d, n)):
                continue
            seen.add(low)
            if len(low) <= 4 or low in words:
                continue  # an ordinary word ("red", "friday") identifies nothing; add it to terms.txt if it does
            out.append(("block", n, "folder " + os.path.join(d, n)))
    if cfg.get("machine_terms", True):
        for n in sorted(machine_names()):
            if n.lower() not in seen and n.lower() not in skip:
                out.append(("block", n, "this machine"))
    return out


class Rules(object):
    def __init__(self, entry=None, use_harvest=True):
        self.entry = entry or {}
        e = self.entry
        ident = e.get("identity") or {}
        self.identity = (ident.get("name", ""), ident.get("email", "").lower())
        self.self_names = set(e.get("self_names", []))
        terms = [(s, t, "terms.txt") for s, t in read_terms_file(os.path.join(STATE, "terms.txt"))]
        if "publify" not in {n.lower() for n in self.self_names}:
            terms.append(("block", "publify", "the checks' own name: a published file must not reveal them"))
        if use_harvest:
            terms += harvest(self.self_names)
        terms += [("block", t, "repo terms") for t in e.get("terms", [])]
        terms += [("warn", t, "repo warn-terms") for t in e.get("warn_terms", [])]
        allow = read_list_file(os.path.join(STATE, "allow.txt")) + list(e.get("allow", []))
        allow += [x for x in (ident.get("name"), ident.get("email"), e.get("gh_user")) if x]
        allow += list(self.self_names)
        for r in e.get("public_remotes", []):
            allow += [r, remote_slug(r)]
        lows = {a.lower() for a in allow}
        self.block, self.warn = [], []
        seen = set()
        for sev, t, src in terms:
            lab = label_of(t)
            if lab.lower() in lows or (sev, lab.lower()) in seen:
                continue
            seen.add((sev, lab.lower()))
            try:
                rx = term_regex(t)
            except re.error:
                continue
            (self.block if sev == "block" else self.warn).append((lab, rx, src))
        cfg = load_config()
        self.paths = list(PATHS) + [re.compile(re.escape(x.rstrip("/")) + r"(?![A-Za-z0-9_-])")
                                    for x in cfg.get("private_paths", []) if x]
        allow = sorted({a for a in allow if a}, key=len, reverse=True)
        self.allow_rx = re.compile("|".join(re.escape(a) for a in allow), re.I) if allow else None

    def spans(self, line):
        """Character spans of allowed phrases; a hit is excused only when it lies wholly inside one."""
        if not self.allow_rx:
            return []
        return [(m.start(), m.end()) for m in self.allow_rx.finditer(line)]


def first_hit(rx, line, spans):
    for m in rx.finditer(line):
        if not any(s <= m.start() and m.end() <= e for s, e in spans):
            return m
    return None


def finding(sev, kind, match, path=None, line=None, text="", fix=None):
    f = {"severity": sev, "kind": kind, "match": match, "path": path or "", "line": line, "text": text}
    if fix:
        f["fix"] = fix
    return f


def check_line(line, rules, mode, path=None, ln=None):
    """mode: message | content | outward | scan | ocr | meta."""
    if not line or not line.strip():
        return []
    sp = rules.spans(line)
    out = []

    def add(sev, kind, match, fix=None):
        out.append(finding(sev, kind, match, path, ln, line.rstrip("\n"), fix))

    for rx in ATTRIB_ANY:
        hit = first_hit(rx, line, sp)
        if hit:
            add("block", "ai-attribution", hit.group(0))
            break
    if mode not in ("ocr",):
        for name, sev, rx in SECRETS:
            hit = first_hit(rx, line, sp)
            if hit:
                add(sev, "secret:" + name, hit.group(0)[:12] + "...")
    for rx in rules.paths:
        hit = first_hit(rx, line, sp)
        if hit:
            add("block", "private-path", hit.group(0))
            break
    for lab, rx, src in rules.block:
        if mode == "ocr" and len(lab) < 5:
            continue
        hit = first_hit(rx, line, sp)
        if hit:
            add("block", "private-name", hit.group(0))
    if mode in ("ocr",):
        return out
    for lab, rx, src in rules.warn:
        hit = first_hit(rx, line, sp)
        if hit:
            add("warn", "name", hit.group(0))
    if not any(f["kind"] == "ai-attribution" for f in out):
        hit = first_hit(VENDOR, line, sp)
        if hit:
            add("warn", "ai-vendor-mention", hit.group(0))
    for hit in (EMAIL.finditer(line) if "@" in line else ()):
        em = hit.group(0)
        if em.lower() == rules.identity[1] or EMAIL_OK.search(em) or any(
                s <= hit.start() and hit.end() <= e for s, e in sp):
            continue
        add("warn", "email", em)
        break
    if mode == "scan":
        hit = first_hit(DEV_HISTORY, line, sp)
        if hit:
            add("warn", "dev-history", hit.group(0))
    return out


def check_text(text, rules, mode, path=None, first_line=1):
    out = []
    for i, line in enumerate(text.splitlines()):
        if len(line) <= 4000:
            out.extend(check_line(line, rules, mode, path, first_line + i))
            continue
        for j in range(0, len(line), 3800):  # long lines (minified code, SVG paths): overlapping windows
            out.extend(check_line(line[j:j + 4000], rules, mode, path, first_line + i))
    return dedupe(out)


def strip_attribution(text):
    kept, removed = [], []
    for line in text.splitlines():
        if any(rx.search(line) for rx in ATTRIB_LINE):
            removed.append(line)
        else:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    new = "\n".join(kept) + ("\n" if kept else "")
    return new, removed


def tooling_path(path, entry=None):
    """(severity, reason) when a tracked path is agent tooling, a secret file or local junk."""
    allowed = set((entry or {}).get("allow_paths", []))
    p = path.replace("\\", "/")
    if p in allowed:
        return None
    parts = p.split("/")
    base = parts[-1].lower()
    cfg = load_config()
    dirs = TOOLING_DIRS | {d.lower().strip("/") for d in cfg.get("tooling_dirs", [])}
    prefixes = tuple(TOOLING_PREFIX) + tuple(x.lower() for x in cfg.get("tooling_prefixes", []))
    if p == ".github/copilot-instructions.md" or base in TOOLING_NAMES:
        return ("block", TOOLING_NAMES.get(base, "agent instructions"))
    for comp in parts[:-1]:
        if comp.lower() in dirs:
            return ("block", "agent or local tool folder " + comp + "/")
    for pre in prefixes:
        if p.lower().startswith(pre):
            return ("block", "local workflow output " + pre)
    if SECRET_FILE.search(p):
        return ("block", "credential or secret file")
    if WARN_FILE.search(p):
        return ("warn", "local or generated file")
    return None


# ----------------------------------------------------------------------------- binary files: metadata, strings, OCR

GPS_KEY = re.compile(r"(?i)(gps|geotag|latitude|longitude|:location$|locationcreated|locationshown)")
PERSON_KEY = re.compile(r"(?i)(^|:)(author|artist|creator|by-?line|owner(name)?|cameraownername|lastmodifiedby|"
                        r"xpauthor|hostcomputer|computername|username|company|manager|credit|rights|copyright"
                        r"(notice)?|contact\w*|email)$")
SERIAL_KEY = re.compile(r"(?i)serial")
DEVICE_KEY = re.compile(r"(?i)(^|:)(make|model|lensmodel|lensmake|devicemanufacturer|devicemodelname|devicemodel)$")
HISTORY_KEY = re.compile(r"(?i)(history|derivedfrom|documentid|instanceid|ingredients|pantry|originaldocument)")
SKIP_GROUPS = ("ExifTool:", "System:", "File:", "Composite:", "SourceFile")


def meta_findings(disk_path, display, rules):
    out = []
    if not have("exiftool"):
        out.append(finding("warn", "metadata-unchecked", "exiftool missing", display))
        return out
    rc, so, _ = runs(["exiftool", "-j", "-a", "-G1", "-s", "-n", "-struct", disk_path], timeout=60)
    try:
        data = json.loads(so)[0] if so.strip() else {}
    except (ValueError, IndexError):
        data = {}
    ident = [x.lower() for x in (rules.identity[0], rules.identity[1], rules.entry.get("gh_user", "")) if x]
    for k, v in data.items():
        if k.startswith(SKIP_GROUPS):
            continue
        val = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
        if not val.strip() or val.strip() in ("0", "[]", "{}", "\"\""):
            continue
        short = k.split(":", 1)[-1]
        fix = "publify strip-meta " + shlex.quote(display)
        if GPS_KEY.search(k):
            out.append(finding("block", "metadata:location", k, display, None, val[:200], fix))
            continue
        if PERSON_KEY.search(short):
            if not any(i and i in val.lower() for i in ident):
                out.append(finding("block", "metadata:person", k, display, None, val[:200], fix))
            continue
        if SERIAL_KEY.search(short):
            out.append(finding("block", "metadata:serial", k, display, None, val[:200], fix))
            continue
        if DEVICE_KEY.search(short):
            out.append(finding("warn", "metadata:device", k, display, None, val[:200], fix))
            continue
        if HISTORY_KEY.search(short):
            out.append(finding("warn", "metadata:history", k, display, None, val[:200], fix))
        for f in check_line(val[:2000], rules, "meta", display):
            if f["severity"] == "block" or f["kind"] in ("email",):
                f["kind"] = "metadata:" + f["kind"]
                f["match"] = k + " = " + f["match"]
                f["fix"] = fix
                out.append(f)
    return out


def strings_findings(disk_path, display, rules):
    try:
        size = os.path.getsize(disk_path)
        with open(disk_path, "rb") as f:
            if size <= 32 * 1024 * 1024:
                b = f.read()
            else:
                b = f.read(16 * 1024 * 1024)
                f.seek(-16 * 1024 * 1024, 2)
                b += f.read()
    except OSError:
        return []
    runs_ = re.findall(rb"[\x20-\x7e]{6,}", b)
    text = "\n".join(r.decode("ascii", "replace") for r in runs_)
    out = []
    for f in check_text(text, rules, "ocr", display):
        f["kind"] = "embedded:" + f["kind"]
        f["line"] = None
        out.append(f)
    return out


def zipdoc_findings(disk_path, display, rules):
    out = []
    try:
        z = zipfile.ZipFile(disk_path)
    except (zipfile.BadZipFile, OSError):
        return out
    total = 0
    with z:
        for info in z.infolist():
            n = info.filename
            if not n.endswith((".xml", ".rels")) or total > 20 * 1024 * 1024:
                continue
            total += info.file_size
            raw = z.read(n).decode("utf-8", "replace")
            if n.endswith(("core.xml", "app.xml")):
                for tag in ("dc:creator", "cp:lastModifiedBy", "Company", "Manager"):
                    for m in re.finditer(r"<%s[^>]*>([^<]+)</%s>" % (tag, tag), raw):
                        out.append(finding("block", "metadata:person", tag, display, None, m.group(1),
                                           "remove the author fields (File > Properties) or re-export"))
            txt = re.sub(r"<[^>]+>", " ", raw)
            for f in check_text(txt, rules, "ocr", display + "!" + n):
                out.append(f)
    return out


def pdf_findings(disk_path, display, rules):
    out = []
    if have("pdftotext"):
        rc, txt, _ = runs(["pdftotext", "-q", disk_path, "-"], timeout=120)
        if rc == 0:
            out += [f for f in check_text(txt, rules, "content", display) if f["severity"] == "block"]
    return out


def frames_for(disk_path, ext, tmpdir):
    """Still images to OCR: the file itself, or up to three frames of an animation or video."""
    if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
        return [(disk_path, "")]
    frames = []
    if ext in (".heic", ".heif", ".webp") and have("sips"):
        o = os.path.join(tmpdir, "conv.png")
        if runs(["sips", "-s", "format", "png", disk_path, "--out", o], timeout=60)[0] == 0:
            return [(o, "")]
    if not have("ffmpeg"):
        return frames
    dur = 0.0
    if have("ffprobe"):
        rc, so, _ = runs(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nw=1:nk=1", disk_path], timeout=30)
        try:
            dur = float(so.strip())
        except ValueError:
            dur = 0.0
    times = [0.0] if dur <= 0 else sorted({round(dur * x, 2) for x in (0.1, 0.5, 0.9)})
    for i, t in enumerate(times):
        o = os.path.join(tmpdir, "frame%d.png" % i)
        rc, _, _ = runs(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", disk_path, "-frames:v", "1", o],
                        timeout=60)
        if rc == 0 and os.path.exists(o):
            frames.append((o, " (frame at %.1fs)" % t))
    return frames


def ocr_findings(disk_path, display, rules):
    ext = os.path.splitext(display)[1].lower()
    if not have("tesseract") or ext not in OCR_EXT:
        return []
    out = []
    tmp = tempfile.mkdtemp(prefix="publify-ocr-")
    try:
        for img, label in frames_for(disk_path, ext, tmp):
            rc, txt, _ = runs(["tesseract", img, "stdout", "--psm", "3"], timeout=120)
            if rc != 0:
                continue
            for f in check_text(txt, rules, "ocr", display + label):
                f["kind"] = "visible-text:" + f["kind"]
                f["fix"] = "the picture shows this text: re-shoot, crop or blur it"
                out.append(f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def binary_findings(disk_path, display, rules, ocr=False):
    ext = os.path.splitext(display)[1].lower()
    out = []
    if ext in MEDIA_EXT or ext == "":
        out += meta_findings(disk_path, display, rules)
    if ext in ZIPDOC_EXT:
        out += zipdoc_findings(disk_path, display, rules)
    elif ext in PDF_EXT:
        out += pdf_findings(disk_path, display, rules)
    out += strings_findings(disk_path, display, rules)
    if ocr:
        out += ocr_findings(disk_path, display, rules)
    return dedupe(out)


def dedupe(fs):
    seen, out = set(), []
    for f in fs:
        k = (f["severity"], f["kind"], f["match"].lower(), f["path"], f.get("line"))
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def is_binary(b):
    return b"\0" in b[:8192]


# ----------------------------------------------------------------------------- reporting

def excerpt(f, width=200):
    t = (f.get("text") or "").strip()
    if len(t) <= width:
        return t
    i = t.lower().find((f.get("match") or "").lower())
    i = max(0, i - width // 3)
    return ("..." if i else "") + t[i:i + width] + "..."


def format_report(findings, title, max_warn=None):
    blocks = [f for f in findings if f["severity"] == "block"]
    warns = [f for f in findings if f["severity"] == "warn"]
    lines = ["publify: %s: %d to fix, %d to review" % (title, len(blocks), len(warns))]
    shown = blocks + (warns if max_warn is None else warns[:max_warn])
    for f in shown:
        loc = f["path"] + (":%s" % f["line"] if f.get("line") else "")
        lines.append("  [%s] %s  %s  %r" % (f["severity"], f["kind"], loc, f["match"]))
        ex = excerpt(f)
        if ex and ex != f["match"]:
            lines.append("        " + ex)
        if f.get("fix"):
            lines.append("        fix: " + f["fix"])
    if max_warn is not None and len(warns) > max_warn:
        lines.append("  (+%d more to review: publify scan <repo>)" % (len(warns) - max_warn))
    return "\n".join(lines)


def log_event(kind, detail):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "guard.log"), "a", encoding="utf-8") as f:
            f.write("%s\t%s\t%s\n" % (now_utc(), kind, detail.replace("\n", " ")[:500]))
    except OSError:
        pass


# ----------------------------------------------------------------------------- scan (the one-shot audit)

def list_files(root, tracked_only):
    top, _ = git_dirs(root)
    if top and os.path.realpath(root) == top:
        args = ["ls-files", "-z"] if tracked_only else ["ls-files", "-z", "-co", "--exclude-standard"]
        rc, out, _ = git(args, root)
        if rc == 0:
            return [p for p in out.split("\0") if p], True
    res = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for n in files:
            res.append(os.path.relpath(os.path.join(d, n), root))
    return sorted(res), False


def scan_history(root, rules, entry, since=None):
    out = []
    rng = [since + "..HEAD"] if since else ["HEAD"]
    rc, so, _ = git(["log", "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%ad%x1f%cd%x1f%B%x1e", "--date=raw"] + rng, root)
    if rc != 0:
        return out
    ident = (entry or {}).get("identity")
    idents = {}
    for rec in so.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        parts = rec.split("\x1f")
        if len(parts) < 8:
            continue
        h, an, ae, cn, ce, ad, cd, msg = parts[:8]
        for who in ((an, ae), (cn, ce)):
            idents[who] = idents.get(who, 0) + 1
        loc = "commit " + h[:10]
        if ident and (an != ident["name"] or ae.lower() != ident["email"].lower() or
                      cn != ident["name"] or ce.lower() != ident["email"].lower()):
            out.append(finding("block", "history:identity", "%s <%s>" % (an, ae), loc, None, msg.split("\n")[0],
                               "history carries another identity: publish from a fresh root (publify fresh-root)"))
        for f in check_text(msg, rules, "message", loc):
            f["kind"] = "history:" + f["kind"]
            if f["severity"] == "block":
                f["fix"] = "history carries this: publish from a fresh root, or rewrite it"
            out.append(f)
    if not ident and len(idents) > 0:
        for (n, e), c in sorted(idents.items(), key=lambda x: -x[1]):
            out.append(finding("warn", "history:identity", "%s <%s>" % (n, e), "history", None,
                               "%d commits" % c, "decide the public identity; other identities mean a fresh root"))
    return out


def scan_tree(root, rules, entry=None, tracked_only=True, ocr=True, history=True, since=None, gitleaks=True):
    root = os.path.realpath(root)
    files, is_repo = list_files(root, tracked_only)
    findings = []
    for rel in files:
        full = os.path.join(root, rel)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        tp = tooling_path(rel, entry)
        if tp:
            findings.append(finding(tp[0], "file", rel, rel, None, tp[1],
                                    "untrack it (git rm --cached) and keep it local, or delete it"))
        if os.path.basename(rel) == ".gitignore":
            for i, line in enumerate(read_text(full).splitlines(), 1):
                s = line.strip().strip("/").lower()
                extra = {d.lower().strip("/") for d in load_config().get("tooling_dirs", [])}
                pre = tuple(x.lower().strip("/") for x in load_config().get("tooling_prefixes", []))
                if s and not s.startswith("#") and s not in (".ds_store", "thumbs.db") and (
                        s.strip("*") in (TOOLING_DIRS | extra) or s in TOOLING_NAMES or
                                                    s.startswith((".claude",) + pre)):
                    findings.append(finding("warn", "gitignore-names-tooling", line.strip(), rel, i, line,
                                            "move the line to .git/info/exclude so the public file names no tools"))
        try:
            with open(full, "rb") as fh:
                head = fh.read(8192)
        except OSError:
            continue
        ext = os.path.splitext(rel)[1].lower()
        if is_binary(head) or ext in MEDIA_EXT:
            findings += binary_findings(full, rel, rules, ocr=ocr)
            continue
        if os.path.getsize(full) > 5 * 1024 * 1024:
            findings.append(finding("warn", "large-text-unread", rel, rel, None, "over 5 MB: checked by grep only"))
        findings += check_text(read_text(full), rules, "scan", rel)
    if is_repo and history:
        findings += scan_history(root, rules, entry, since)
    if gitleaks and have("gitleaks"):
        keep = set(files)
        findings += [f for f in gitleaks_findings(root) if f["path"] in keep]
    return dedupe(findings)


def gitleaks_findings(root):
    out = []
    tmp = tempfile.mkdtemp(prefix="publify-gl-")
    rep = os.path.join(tmp, "r.json")
    try:
        runs(["gitleaks", "dir", root, "--no-banner", "--exit-code", "0", "--report-format", "json",
              "--report-path", rep], timeout=300)
        if os.path.isfile(rep):
            with open(rep, encoding="utf-8") as f:
                data = json.load(f) or []
            for d in data:
                p = os.path.relpath(d.get("File", ""), root) if d.get("File") else ""
                rule = d.get("RuleID", "?")
                out.append(finding("warn" if rule == "generic-api-key" else "block", "secret:gitleaks:" + rule,
                                   (d.get("Match") or "")[:12] + "...",
                                   p, d.get("StartLine"), "", "remove it and ROTATE the credential"))
    except (OSError, ValueError):
        pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ----------------------------------------------------------------------------- git hook checks

def ident_ok(entry, name, email):
    i = entry["identity"]
    return name.strip() == i["name"] and email.strip().lower() == i["email"].lower()


def ident_fix(entry):
    i = entry["identity"]
    return ("git config user.name %s && git config user.email %s (and unset any GIT_AUTHOR_*/GIT_COMMITTER_* "
            "variables)" % (shlex.quote(i["name"]), shlex.quote(i["email"])))


def parse_patch(patch):
    """Added lines of a unified diff: [(path, lineno, text)]."""
    out, path, ln, header = [], None, 0, False
    for raw in patch.split("\n"):
        if raw.startswith("diff --git "):
            path, header = None, True
            continue
        if header and raw.startswith("+++ "):
            p = raw[4:]
            if p.startswith('"') and p.endswith('"'):
                p = p[1:-1].encode("utf-8").decode("unicode_escape")
            path = None if p == "/dev/null" else (p[2:] if p.startswith("b/") else p)
            continue
        if header and raw.startswith("--- "):
            continue
        if raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            ln = int(m.group(1)) if m else 0
            header = False
            continue
        if header:
            continue
        if raw.startswith("+") and path:
            out.append((path, ln, raw[1:]))
            ln += 1
    return out


def content_findings_from_patch(patch, rules):
    out = []
    for path, ln, text in parse_patch(patch):
        out += check_line(text, rules, "content", path, ln)
    return out


def blob_findings(root, spec, display, rules, ocr):
    rc, data, _ = run(["git", "cat-file", "blob", spec], cwd=root, timeout=120)
    if rc != 0:
        return []
    tmp = tempfile.mkdtemp(prefix="publify-blob-")
    try:
        p = os.path.join(tmp, "f" + os.path.splitext(display)[1].lower())
        with open(p, "wb") as f:
            f.write(data)
        return binary_findings(p, display, rules, ocr=ocr)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def numstat_binaries(text):
    """Binary paths from `--numstat -z` output."""
    res = []
    toks = text.split("\0")
    i = 0
    while i < len(toks):
        t = toks[i]
        if not t:
            i += 1
            continue
        parts = t.split("\t")
        if len(parts) >= 3:
            add, rem, p = parts[0], parts[1], parts[2]
            if p == "" and i + 2 < len(toks):
                p = toks[i + 2]
                i += 2
            if add == "-" and rem == "-":
                res.append(p)
        i += 1
    return res


def chain(name, args, stdin_bytes, entry):
    prev = entry.get("prev_hooks_dir")
    if not prev:
        return 0
    if not os.path.isabs(prev):
        prev = os.path.join(os.getcwd(), prev)
    h = os.path.join(prev, name)
    if os.path.realpath(os.path.dirname(h)) == os.path.realpath(hooks_dir(entry)):
        return 0
    if os.path.isfile(h) and os.access(h, os.X_OK):
        p = subprocess.run([h] + list(args), input=stdin_bytes)
        return p.returncode
    return 0


def hooks_dir(entry):
    return os.path.join(entry["git_common_dir"], HOOKS_DIRNAME)


def hook_commit_msg(entry, rules, args):
    f = args[0]
    text = read_text(f)
    new, removed = strip_attribution(text)
    if removed:
        write_atomic(f, new)
        eprint("publify: removed %d AI attribution line(s) from the commit message." % len(removed))
        log_event("stripped", "%s: %s" % (entry["slug"], " | ".join(removed)))
    kept = []
    for l in new.splitlines():
        if l.startswith("# ") and ">8" in l:
            break  # git's scissors line: below it is the verbose diff
        if l == "#" or l.startswith(("# ", "#\t")):
            continue  # git's own template comments
        kept.append(l)
    body = "\n".join(kept)
    fs = check_text(body, rules, "message", "commit message")
    blocks = [x for x in fs if x["severity"] == "block"]
    if blocks:
        eprint(format_report(fs, "commit refused (%s is published)" % entry["slug"], max_warn=10))
        eprint("  The message must be about this project only. Rewrite it, then commit again.")
        log_event("blocked-commit-msg", "%s: %s" % (entry["slug"], blocks[0]["match"]))
        return 1
    if fs:
        eprint(format_report(fs, "commit message notes", max_warn=10))
    return 0


def hook_pre_commit(entry, rules, args):
    root = os.getcwd()
    fs = []
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        rc, out, _ = git(["var", var], root)
        n, e = parse_ident(out)
        if rc != 0 or not ident_ok(entry, n, e):
            fs.append(finding("block", "identity", "%s <%s>" % (n, e), var, None,
                              "this repository publishes as %s <%s>" % (entry["identity"]["name"],
                                                                        entry["identity"]["email"]),
                              ident_fix(entry)))
    rc, names, _ = git(["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"], root)
    paths = [p for p in names.split("\0") if p]
    for p in paths:
        tp = tooling_path(p, entry)
        if tp:
            fs.append(finding(tp[0], "file", p, p, None, tp[1], "git rm --cached %s (keep it local)" % shlex.quote(p)))
    rc, patch, _ = git(["diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR"], root)
    fs += content_findings_from_patch(patch, rules)
    rc, ns, _ = git(["diff", "--cached", "--numstat", "-z", "--diff-filter=ACMR"], root)
    binaries = set(numstat_binaries(ns)) | {p for p in paths if os.path.splitext(p)[1].lower() in MEDIA_EXT}
    for p in sorted(binaries):
        fs += blob_findings(root, ":" + p, p, rules, ocr=entry.get("ocr_on_commit", False))
    fs = dedupe(fs)
    blocks = [x for x in fs if x["severity"] == "block"]
    if blocks:
        eprint(format_report(fs, "commit refused (%s is published)" % entry["slug"], max_warn=15))
        eprint("  Fix the lines above (this project only: no other companies, projects, people, machines,")
        eprint("  home paths, agent tooling or credentials), stage again and commit.")
        log_event("blocked-pre-commit", "%s: %s" % (entry["slug"], blocks[0]["match"]))
        return 1
    if fs:
        eprint(format_report(fs, "commit notes (review, not blocking)", max_warn=15))
    return 0


def is_public_remote(entry, name, url):
    n = norm_remote(url)
    if n in entry.get("private_remotes", []):
        return False
    return True  # public, or unknown: an unknown destination is treated as public


def remote_tips(root, url):
    """Commits the remote really has (ls-remote), limited to those present locally."""
    rc, out, _ = git(["ls-remote", url], root, timeout=90)
    tips = set()
    if rc == 0:
        for line in out.splitlines():
            sha = line.split("\t")[0].strip()
            if len(sha) == 40 and git(["cat-file", "-e", sha + "^{commit}"], root, timeout=10)[0] == 0:
                tips.add(sha)
    return tips


def commits_to_push(root, local_sha, remote_sha, tips):
    args = ["rev-list", "--reverse", "--topo-order", local_sha]
    excl = set(tips)
    if remote_sha != ZERO and git(["cat-file", "-e", remote_sha + "^{commit}"], root)[0] == 0:
        excl.add(remote_sha)
    if excl:
        args += ["--not"] + sorted(excl)
    rc, out, _ = git(args, root)
    return out.split() if rc == 0 else []


def commit_findings(root, entry, rules, c, ocr):
    fs = []
    rc, rec, _ = git(["show", "-s", "--format=%an%x1f%ae%x1f%cn%x1f%ce%x1f%ad%x1f%cd%x1f%B", "--date=raw", c], root)
    parts = rec.split("\x1f")
    if len(parts) < 7:
        return fs
    an, ae, cn, ce, ad, cd, msg = parts[:7]
    loc = "commit " + c[:10]
    subj = msg.split("\n")[0]
    for role, n, e in (("author", an, ae), ("committer", cn, ce)):
        if not ident_ok(entry, n, e):
            fs.append(finding("block", "identity:" + role, "%s <%s>" % (n, e), loc, None, subj,
                              "publify repair  (rewrites unpushed commits with the public identity)"))
    for f in check_text(msg, rules, "message", loc):
        if f["kind"] == "ai-attribution":
            f["fix"] = "publify repair  (removes attribution lines from unpushed commits)"
        fs.append(f)
    if entry.get("utc", True):
        for role, d in (("author", ad), ("committer", cd)):
            if not d.strip().endswith("+0000"):
                fs.append(finding("warn", "timezone:" + role, d.strip(), loc, None, subj,
                                  "publify repair  (records the dates in UTC)"))
    rc, patch, _ = git(["show", "--diff-merges=first-parent", "--format=", "-U0", "--no-color", "--no-ext-diff", c], root)
    for f in content_findings_from_patch(patch, rules):
        f["path"] = "%s (in %s)" % (f["path"], c[:10])
        fs.append(f)
    rc, ns, _ = git(["show", "--diff-merges=first-parent", "--format=", "--numstat", "-z", c], root)
    rc2, names, _ = git(["show", "--diff-merges=first-parent", "--format=", "--name-only", "--diff-filter=ACMR", "-z", c], root)
    changed = [p for p in names.split("\0") if p]
    bins = set(numstat_binaries(ns)) | {p for p in changed if os.path.splitext(p)[1].lower() in MEDIA_EXT}
    for p in sorted(bins):
        if p in changed:
            for f in blob_findings(root, "%s:%s" % (c, p), "%s (in %s)" % (p, c[:10]), rules, ocr):
                fs.append(f)
    for p in changed:
        tp = tooling_path(p, entry)
        if tp:
            fs.append(finding(tp[0], "file", p, "%s (in %s)" % (p, c[:10]), None, tp[1]))
    return fs


def hook_pre_push(entry, rules, args, stdin_bytes):
    root = os.getcwd()
    name = args[0] if args else ""
    url = args[1] if len(args) > 1 else ""
    if not is_public_remote(entry, name, url):
        return 0
    fs = []
    ocr = entry.get("ocr_on_push", True)
    tips = remote_tips(root, url) if url else set()
    for line in stdin_bytes.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        lref, lsha, rref, rsha = parts[:4]
        if lsha == ZERO:
            continue
        rc, otype, _ = git(["cat-file", "-t", lsha], root)
        otype = otype.strip()
        if otype == "tag":
            rc, tag, _ = git(["cat-file", "tag", lsha], root)
            m = re.search(r"^tagger (.*?) <([^>]*)>", tag, re.M)
            if m and not ident_ok(entry, m.group(1), m.group(2)):
                fs.append(finding("block", "identity:tagger", "%s <%s>" % (m.group(1), m.group(2)), lref, None, "",
                                  "re-create the tag as " + entry["identity"]["name"]))
            body = tag.split("\n\n", 1)[1] if "\n\n" in tag else ""
            fs += check_text(body, rules, "message", lref)
            rc, ptype, _ = git(["cat-file", "-t", lsha + "^{}"], root)
            otype = ptype.strip()
            rc, peeled, _ = git(["rev-parse", lsha + "^{}"], root)
            lsha = peeled.strip() or lsha
        if otype == "blob":
            rc, blob, _ = run(["git", "cat-file", "blob", lsha], cwd=root)
            fs += (check_text(blob.decode("utf-8", "replace"), rules, "content", lref) if not is_binary(blob[:8192])
                   else blob_findings(root, lsha, lref, rules, ocr))
            continue
        if otype not in ("commit",):
            fs.append(finding("block", "tag-target", otype or "unknown", lref, None, "",
                              "tag a commit; tags of trees are not checked"))
            continue
        for c in commits_to_push(root, lsha, rsha, tips):
            fs += commit_findings(root, entry, rules, c, ocr)
    fs = dedupe(fs)
    blocks = [x for x in fs if x["severity"] == "block"]
    if blocks:
        eprint(format_report(fs, "push to %s refused (%s is published)" % (url or name, entry["slug"]), max_warn=15))
        eprint("  Nothing was sent. Metadata problems (identity, attribution, dates) on unpushed commits:")
        eprint("  publify repair. Content problems: edit, commit, and squash the earlier commit away")
        eprint("  (it would still be readable in the public history).")
        log_event("blocked-push", "%s: %s" % (entry["slug"], blocks[0]["match"]))
        return 1
    if fs:
        eprint(format_report(fs, "push notes (review, not blocking)", max_warn=15))
    return 0


def in_sequence(gd):
    return any(os.path.exists(os.path.join(gd, n)) for n in
               ("rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD", "MERGE_HEAD", "sequencer", "BISECT_LOG"))


def hook_post_commit(entry, rules, args):
    if not entry.get("utc", True) or os.environ.get("PUBLIFY_INTERNAL") == "1":
        return 0
    root = os.getcwd()
    gd = git_dir(root)
    if gd and in_sequence(gd):
        return 0
    rc, out, _ = git(["show", "-s", "--format=%H%x1f%T%x1f%P%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%ad%x1f%cd",
                      "--date=raw", "HEAD"], root)
    parts = out.strip().split("\x1f")
    if rc != 0 or len(parts) < 9:
        return 0
    head, tree, parents, an, ae, cn, ce, ad, cd = parts[:9]
    if ad.endswith("+0000") and cd.endswith("+0000"):
        return 0
    rc, raw, _ = run(["git", "cat-file", "commit", head], cwd=root)
    msg = raw.split(b"\n\n", 1)[1] if b"\n\n" in raw else b""
    env = dict(os.environ)
    env.update({"PUBLIFY_INTERNAL": "1", "GIT_AUTHOR_NAME": an, "GIT_AUTHOR_EMAIL": ae, "GIT_COMMITTER_NAME": cn,
                "GIT_COMMITTER_EMAIL": ce, "GIT_AUTHOR_DATE": ad.split()[0] + " +0000",
                "GIT_COMMITTER_DATE": cd.split()[0] + " +0000"})
    cmd = ["git", "commit-tree", tree]
    for p_ in parents.split():
        cmd += ["-p", p_]
    rc, new, err = run(cmd + ["-F", "-"], cwd=root, data=msg, env=env)
    new = new.decode().strip()
    if rc != 0 or not new:
        eprint("publify: could not record this commit's dates in UTC; publify repair fixes it before a push.")
        return 0
    rc, _, err = git(["update-ref", "-m", "publify: dates in UTC", "HEAD", new, head], root, env=env)
    if rc != 0:
        eprint("publify: could not record this commit's dates in UTC (%s)" % err.strip()[:200])
    return 0


def cmd_hook(a):
    name = a.name
    args = a.args
    stdin_bytes = b""
    if name == "pre-push" or not sys.stdin.isatty():
        try:
            stdin_bytes = sys.stdin.buffer.read() if name == "pre-push" else b""
        except (OSError, ValueError):
            stdin_bytes = b""
    root = os.getcwd()
    top, cd = git_dirs(root)
    entry = entry_for_common(cd)
    if not entry:
        eprint("publify: this clone's hooks point at publify but it has no registry entry in %s;" % REG_DIR)
        eprint("  refusing. Re-arm it (publify arm %s ...) or restore its hooks (publify disarm %s)." % (top, top))
        return 1
    rules = Rules(entry)
    rc = 0
    if name == "commit-msg":
        rc = hook_commit_msg(entry, rules, args)
    elif name in ("pre-commit", "pre-merge-commit"):
        rc = hook_pre_commit(entry, rules, args)
    elif name == "pre-push":
        rc = hook_pre_push(entry, rules, args, stdin_bytes)
    elif name == "post-commit":
        rc = hook_post_commit(entry, rules, args)
    if rc != 0:
        return rc
    return chain(name, args, stdin_bytes, entry)


# ----------------------------------------------------------------------------- agent guard (Claude Code, Codex, Antigravity)

PUNCT_CHARS = "();<>|&\n"
REDIRECTS = (">", ">>", ">|", "&>", "&>>", ">&")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
WRAPPERS = {"sudo", "env", "command", "nohup", "time", "exec", "builtin", "caffeinate", "nice", "timeout", "xargs",
            "stdbuf", "doas", "arch", "unbuffer", "noglob"}
WRAPPER_ARG_FLAGS = {"env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, "nice": {"-n"},
                     "sudo": {"-u", "-g", "-C", "-h", "-p", "-U"}, "timeout": {"-s", "-k", "--signal", "--kill-after"},
                     "xargs": {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a"}, "stdbuf": {"-i", "-o", "-e"},
                     "caffeinate": {"-t", "-w"}, "arch": {"-arch"}}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
IDENT_VARS = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")
OUTWARD_GH = {("pr", "create"), ("pr", "edit"), ("pr", "comment"), ("pr", "review"), ("pr", "merge"),
              ("issue", "create"), ("issue", "edit"), ("issue", "comment"), ("release", "create"),
              ("release", "edit"), ("repo", "edit"), ("label", "create"), ("label", "edit"),
              ("discussion", "create"), ("api", None)}
GH_TEXT_FLAGS = {"-t", "--title", "-b", "--body", "--notes", "-d", "--description", "--subject", "-m", "--message"}
GH_FILE_FLAGS = {"--body-file", "--notes-file", "--input"}
SEQ_CMDS = ("commit", "merge", "am", "rebase", "cherry-pick", "revert", "push", "pull")
MCP_WRITE_FILES = ("push_files", "create_or_update_file", "delete_file")
GIT_SUBCMDS = set("""add am annotate apply archive bisect blame branch bundle cat-file check-attr check-ignore checkout
cherry cherry-pick citool clean clone commit commit-graph commit-tree config count-objects credential describe diff
diff-files diff-index diff-tree difftool fast-export fast-import fetch filter-branch filter-repo for-each-ref
format-patch fsck gc grep gui hash-object help init instaweb interpret-trailers lfs log ls-files ls-remote ls-tree
maintenance merge merge-base merge-file merge-tree mergetool mktag mktree mv name-rev notes pack-refs prune pull push
range-diff read-tree rebase reflog remote repack replace request-pull rerere reset restore rev-list rev-parse revert
rm send-email shortlog show show-branch show-ref sparse-checkout stage stash status stripspace submodule switch
symbolic-ref tag update-index update-ref var verify-commit verify-pack verify-tag version whatchanged worktree
write-tree""".split())
HEREDOC_RE = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
CMDSUB_CAT = re.compile(r"\$\(\s*cat\s+([^)\s]+)\s*\)|`\s*cat\s+([^`\s]+)\s*`")
MUT_ALL = {"rm", "unlink", "rmdir", "chmod", "chown", "truncate", "tee", "mv", "shred", "dd"}
MUT_LAST = {"cp", "install", "ln", "rsync", "ditto"}
MUT_INPLACE = {"sed", "gsed"}
MUT_CODE = {"python", "python3", "ruby", "node", "perl", "osascript", "bun", "deno"}


def split_heredocs(cmd):
    """(command with heredoc bodies removed, the bodies' text). Bodies are data, not commands."""
    lines = cmd.split("\n")
    out, bodies, pending = [], [], []
    for line in lines:
        if pending:
            dash, marker = pending[0]
            test = line.lstrip("\t") if dash else line
            if test.rstrip() == marker:
                pending.pop(0)
                out.append("")
            else:
                bodies.append(line)
            continue
        out.append(line)
        for m in HEREDOC_RE.finditer(line):
            if m.start() > 0 and line[m.start() - 1] == "<":
                continue
            pending.append((m.group(1) == "-", m.group(3)))
    return "\n".join(out), "\n".join(bodies)


def preprocess(cmd):
    """Join backslash-newlines and drop comments exactly where bash would (quote-aware)."""
    out, i, n, sq, dq = [], 0, len(cmd), False, False
    while i < n:
        c = cmd[i]
        if sq:
            out.append(c)
            sq = c != "'"
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            if cmd[i + 1] == "\n":
                i += 2
                continue
            out.append(cmd[i:i + 2])
            i += 2
            continue
        if dq:
            out.append(c)
            dq = c != '"'
            i += 1
            continue
        if c == "'":
            sq = True
        elif c == '"':
            dq = True
        elif c == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|()"):
            while i < n and cmd[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def tokenize(cmd):
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=PUNCT_CHARS)
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        lex.commenters = ""
        return list(lex)
    except ValueError:
        return re.sub(r"([;&|()<>\n])", r" \1 ", cmd).split()


def split_segments(toks):
    """[(tokens, the punctuation right before them)]"""
    segs, cur, before = [], [], ""
    for t in toks:
        if t and all(c in PUNCT_CHARS for c in t):
            if cur:
                segs.append((cur, before))
                cur = []
            before = t
        else:
            cur.append(t)
    if cur:
        segs.append((cur, before))
    return segs


def cmdsubs(token):
    """Inner commands of $(...) and `...` inside one token."""
    res, i = [], 0
    while True:
        j = token.find("$(", i)
        if j < 0:
            break
        depth, k = 0, j + 1
        while k < len(token):
            if token[k] == "(":
                depth += 1
            elif token[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        res.append(token[j + 2:k])
        i = k + 1
    res += re.findall(r"`([^`]*)`", token)
    return [r for r in res if r.strip()]


def resolve_dir(p, base):
    """A directory as bash would resolve it, or None when it cannot be known from the text."""
    if p is None:
        return base
    s = p.strip()
    if s in ("$PWD", "${PWD}", "$(pwd)", "`pwd`", "$(pwd -P)", "$(pwd -L)", "."):
        return base
    if re.fullmatch(r"\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)|`\s*git rev-parse --show-toplevel\s*`", s):
        return git_dirs(base)[0] if base else None
    for h in ("${HOME}", "$HOME"):
        if s == h or s.startswith(h + "/"):
            s = HOME + s[len(h):]
    if "$" in s or "`" in s:
        return None
    s = os.path.expanduser(s)
    if not os.path.isabs(s):
        if base is None:
            return None
        s = os.path.join(base, s)
    return os.path.normpath(s)


def seg_command(seg):
    """(command word, args, env assignments) for one pipeline segment, looking through wrappers."""
    env, i = {}, 0
    while i < len(seg):
        t = seg[i]
        if ENV_RE.match(t):
            k, v = t.split("=", 1)
            env[k] = v
            i += 1
            continue
        w = os.path.basename(t).lower().lstrip("`")
        if w in WRAPPERS:
            argf = WRAPPER_ARG_FLAGS.get(w, set())
            i += 1
            while i < len(seg) and (seg[i].startswith("-") or ENV_RE.match(seg[i])):
                if ENV_RE.match(seg[i]):
                    k, v = seg[i].split("=", 1)
                    env[k] = v
                i += 2 if seg[i] in argf else 1
            if w == "timeout" and i < len(seg) and re.match(r"^\d", seg[i]):
                i += 1
            continue
        if w in ("export", "declare", "typeset", "local", "readonly"):
            for x in seg[i + 1:]:
                if ENV_RE.match(x):
                    k, v = x.split("=", 1)
                    env[k] = v
            return "export", seg[i + 1:], env
        break
    if i >= len(seg):
        return None, [], env
    return os.path.basename(seg[i]).lower().lstrip("`"), seg[i + 1:], env


def parse_git_args(args, base):
    i, d, cfg = 0, base, []
    while i < len(args):
        a = args[i]
        if a == "-C" and i + 1 < len(args):
            d = resolve_dir(args[i + 1], d)
            i += 2
            continue
        if a.startswith("-C") and len(a) > 2:
            d = resolve_dir(a[2:], d)
            i += 1
            continue
        if a == "-c" and i + 1 < len(args):
            cfg.append(args[i + 1])
            i += 2
            continue
        if a.startswith("-c") and len(a) > 2:
            cfg.append(a[2:])
            i += 1
            continue
        if a == "--config-env" and i + 1 < len(args):
            cfg.append(args[i + 1])
            i += 2
            continue
        if a.startswith("--config-env="):
            cfg.append(a.split("=", 1)[1])
            i += 1
            continue
        if a.startswith("--git-dir=") or a == "--git-dir":
            v = a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
            g = resolve_dir(v, d)
            d = (os.path.dirname(g) if os.path.basename(g) == ".git" else g) if g else None
            i += 1 if "=" in a else 2
            continue
        if a in ("--work-tree", "--namespace", "--exec-path", "--super-prefix") and i + 1 < len(args):
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        break
    sub = args[i].lower() if i < len(args) else None
    return d, cfg, sub, args[i + 1:]


def is_no_verify(t):
    tt = t.split("=", 1)[0]
    return len(tt) >= 6 and "--no-verify".startswith(tt)


def commit_no_verify(rest):
    for t in rest:
        if t == "--":
            break
        if is_no_verify(t):
            return True
        if t.startswith("-") and not t.startswith("--") and len(t) > 1:
            for ch in t[1:]:
                if ch in "mFcCtuS":
                    break
                if ch == "n":
                    return True
    return False


def flag_values(rest, names):
    vals = []
    for i, t in enumerate(rest):
        for n in names:
            if t == n and i + 1 < len(rest):
                vals.append(rest[i + 1])
            elif n.startswith("--") and t.startswith(n + "="):
                vals.append(t.split("=", 1)[1])
    return vals


def ident_matches(entry, value):
    i = entry["identity"]
    v = value.strip().lower()
    return v in (i["name"].lower(), i["email"].lower()) or (i["email"].lower() in v and i["name"].lower() in v)


def integrity(entry):
    probs = []
    root = entry["root"]
    rc, out, _ = git(["config", "--get", "core.hooksPath"], root, timeout=10)
    want = hooks_dir(entry)
    if os.path.realpath(out.strip()) != os.path.realpath(want):
        probs.append("core.hooksPath no longer points at the publify checks")
    for h in OWN_HOOKS:
        if not os.access(os.path.join(want, h), os.X_OK):
            probs.append("the %s check is missing" % h)
    rc, n, _ = git(["config", "--local", "--get", "user.name"], root, timeout=10)
    rc2, e, _ = git(["config", "--local", "--get", "user.email"], root, timeout=10)
    if not ident_ok(entry, n.strip(), e.strip()):
        probs.append("the repository's git identity is no longer %s <%s>" % (entry["identity"]["name"],
                                                                             entry["identity"]["email"]))
    return probs


def notice(entry):
    i = entry["identity"]
    pub = ", ".join("https://" + r for r in entry.get("public_remotes", []))
    return ("publify: this repository (%s) is published at %s and every commit is authored as %s <%s>. "
            "Never add AI attribution (Co-Authored-By, Claude-Session, 'Generated with' lines; commit hooks strip "
            "them anyway). Tracked files, commit messages, PRs, issues and releases must name only this project: "
            "no company or other-project names, people, machine names, home paths, agent tooling, plans or "
            "credentials. Checks run on every commit and push; when one refuses, fix the content and never bypass "
            "it (--no-verify, core.hooksPath, -c overrides)." % (entry["slug"], pub, i["name"], i["email"]))


def unarmed_registered(d):
    if not d:
        return None
    if d in _UNARMED_CACHE:
        return _UNARMED_CACHE[d]
    res = None
    top, cd = git_dirs(d)
    if cd and not entry_for_common(cd):
        for n, u in remotes(top).items():
            es = entries_for_remote(norm_remote(u))
            if es:
                res = es[0]
                break
    _UNARMED_CACHE[d] = res
    return res


def guarded(d):
    """Does a command run in directory d touch something publify protects? Unknown directory: yes."""
    if d is None:
        return bool(reg_entries())
    return bool(entry_for_dir(d)[0] or unarmed_registered(d))


def protected_path(t, cur):
    if HOOKS_DIRNAME in t:
        return True
    s = t.rstrip("/")
    if not (s.endswith(".git/config") or s == "config" or s.endswith("/config")):
        return False
    full = resolve_dir(s, cur)
    if full is None:
        return s.endswith(".git/config") and bool(reg_entries())
    for e in reg_entries():
        if os.path.realpath(os.path.dirname(full)) == os.path.realpath(e["git_common_dir"]):
            return True
    return False


def mutation_targets(w, rest):
    pos = [t for t in rest if not t.startswith("-")]
    if w in MUT_LAST:
        return pos[-1:]
    if w in MUT_INPLACE:
        return pos if any(t.startswith("-i") or t == "--in-place" for t in rest) else []
    if w in MUT_CODE:
        return [t for t in rest if HOOKS_DIRNAME in t or (".git/config" in t and re.search(
            r"""['"][wa]['"]|write|-i\b|>""", t))]
    return pos


def gh_target(rest, d, env):
    """(entry, slug) for a gh command: --repo/-R or GH_REPO win, else the armed repo around d."""
    for v in flag_values(rest, ["-R", "--repo"]) + ([env["GH_REPO"]] if env.get("GH_REPO") else []):
        es = entries_for_slug(v.split("github.com/")[-1])
        return (es[0] if es else None), v
    for t in rest:
        m = re.match(r"^/?repos/([^/]+/[^/?]+)", t)
        if m:
            es = entries_for_slug(m.group(1))
            if es:
                return es[0], m.group(1)
    if d:
        e = entry_for_dir(d)[0] or unarmed_registered(d)
        if e:
            return e, None
    return None, None


def gh_texts(rest, group):
    texts, files = [], []
    texts += flag_values(rest, sorted(GH_TEXT_FLAGS))
    if group in ("pr", "issue"):
        files += flag_values(rest, ["-F"])
    if group == "release":
        texts += flag_values(rest, ["-n"])
    files += flag_values(rest, sorted(GH_FILE_FLAGS))
    if group == "api":
        for v in flag_values(rest, ["-f", "-F", "--field", "--raw-field"]):
            k, _, val = v.partition("=")
            if val.startswith("@"):
                files.append(val[1:])
            else:
                texts.append(val)
    return texts, files


def config_reasons(sargs, entry):
    """Writes through `git config` that would switch the checks off or change the identity."""
    low = [x.lower() for x in sargs]
    i, sub = 0, None
    if low and low[0] in ("get", "set", "unset", "list", "rename-section", "remove-section", "edit"):
        sub, i = low[0], 1
    scoped_out = any(x in ("--global", "--system", "--file", "-f", "--blob") or x.startswith(("--file=", "--blob="))
                     for x in low)
    write_opt = sub in ("set", "unset", "rename-section", "remove-section", "edit") or any(
        x in ("--unset", "--unset-all", "--replace-all", "--add", "--rename-section", "--remove-section", "--edit",
              "-e") for x in low)
    read_opt = sub in ("get", "list") or any(
        x in ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list", "--get-color",
              "--get-colorbool", "--show-origin", "--show-scope", "--name-only") for x in low)
    pos, j = [], i
    while j < len(sargs):
        t = low[j]
        if t in ("-f", "--file", "--blob", "--type", "-t", "--default", "--comment", "--value"):
            j += 2
            continue
        if not t.startswith("-"):
            pos.append(sargs[j])
        j += 1
    if scoped_out:
        return []
    key = pos[0].lower() if pos else ""
    value = pos[1] if len(pos) > 1 else ""
    removing = any(x in ("--unset", "--unset-all") for x in low) or sub == "unset"
    section_op = any(x in ("--remove-section", "--rename-section") for x in low) or sub in ("rename-section",
                                                                                            "remove-section")
    is_write = write_opt or (not read_opt and len(pos) >= 2)
    out = []
    if section_op and key.split(".")[0] in ("core", "user", "alias", "include", "includeif"):
        out.append("changing the [%s] config section would switch off this repository's checks" % key)
    if not is_write:
        return out
    if key == "core.hookspath":
        out.append("changing core.hooksPath would switch off this repository's publish checks")
    if key.startswith(("include.", "includeif.")):
        out.append("config includes can switch the publish checks off; not allowed in a published repository")
    if key.startswith("alias.") and (removing is False) and re.search(r"no-?v|hookspath|^!", value, re.I):
        out.append("an alias that skips or rewires the checks is not allowed")
    if key in ("user.name", "user.email") and entry and (removing or not ident_matches(entry, value)):
        out.append("this repository commits only as %s <%s>" % (entry["identity"]["name"], entry["identity"]["email"]))
    return out


def check_git(rest, cur, env, ctx, depth):
    d, cfgs, sub, sargs = parse_git_args(rest, cur)
    out = []
    entry = entry_for_dir(d)[0] if d else None
    if d and not entry:
        ue = unarmed_registered(d)
        if ue and sub in SEQ_CMDS + ("tag",):
            out.append("this clone of %s is not armed, so its commits would not be checked. Arm it first: "
                       "publify arm %s --adopt %s" % (ue["slug"], shlex.quote(git_dirs(d)[0] or d), ue["slug"]))
        return out
    if d is None and not reg_entries():
        return out
    unknown = d is None
    if sub and sub not in GIT_SUBCMDS and d:
        rc, val, _ = git(["config", "--get", "alias." + sub], d, timeout=10)
        val = val.strip()
        if val.startswith("!"):
            if re.search(r"no-?v|hookspath", val, re.I):
                out.append("the alias '%s' skips the publish checks" % sub)
            d2, _ = guard_shell(val[1:], d, depth + 1, env)
            out += d2
        elif val:
            try:
                exp = shlex.split(val)
            except ValueError:
                exp = val.split()
            d, c2, sub, sargs = parse_git_args(exp + list(sargs), d)
            cfgs = cfgs + c2
    for c in cfgs:
        k, _, v = c.partition("=")
        kl = k.lower()
        if kl == "core.hookspath":
            out.append("overriding core.hooksPath would skip the publish checks")
        elif kl.startswith(("include.", "includeif.")):
            out.append("config includes on the command line can switch the publish checks off")
        elif kl.startswith("alias."):
            out.append("inline aliases are not allowed in a published repository")
        elif kl in ("user.name", "user.email") and entry and not ident_matches(entry, v):
            out.append("this repository commits only as %s <%s>" % (entry["identity"]["name"], entry["identity"]["email"]))
    for k, v in env.items():
        if k in IDENT_VARS and entry and not ident_matches(entry, v):
            out.append("%s=%s: this repository commits only as %s <%s>" % (
                k, v, entry["identity"]["name"], entry["identity"]["email"]))
        if (k.startswith("GIT_CONFIG_KEY_") and v.lower().startswith(("core.hookspath", "include", "alias."))) or (
                k == "GIT_CONFIG_PARAMETERS" and re.search(r"hookspath|include\.|alias\.", v, re.I)):
            out.append("%s would rewire the publish checks" % k)
    if sub == "config":
        out += config_reasons(sargs, entry)
    if sub in SEQ_CMDS and (any(is_no_verify(t) for t in sargs) or (sub == "commit" and commit_no_verify(sargs))):
        out.append("--no-verify would skip the publish checks" + (" on " + entry["slug"] if entry else ""))
    if unknown and out:
        out.append("(the command's repository cannot be told from its text, so it is treated as published)")
    if entry and sub == "commit":
        for v in flag_values(sargs, ["--author"]):
            if not ident_matches(entry, v):
                out.append("--author %s: this repository commits only as %s <%s>" % (
                    v, entry["identity"]["name"], entry["identity"]["email"]))
        ctx.append(notice(entry))
    if entry and sub == "push":
        for p in integrity(entry):
            out.append("%s; re-arm it before pushing: publify arm %s" % (p, shlex.quote(entry["root"])))
    return out


def check_gh(rest, cur, env, bodies):
    if not rest:
        return []
    group = rest[0]
    action = rest[1] if len(rest) > 1 else None
    if ((group, None) if group == "api" else (group, action)) not in OUTWARD_GH:
        return []
    if group == "api":
        method = (flag_values(rest, ["-X", "--method"]) or [""])[0].upper()
        has_fields = any(t in ("-f", "-F", "--field", "--raw-field", "--input") or
                         t.startswith(("--field=", "--raw-field=", "--input=")) for t in rest)
        if method in ("", "GET") and not has_fields:
            return []
    entry, slug = gh_target(rest, cur, env)
    if not entry:
        return []
    texts, files = gh_texts(rest, group)
    skip = set(files) | set(flag_values(rest, ["-R", "--repo"]))
    joined = " ".join(CMDSUB_CAT.sub(" ", t) for t in rest if t not in skip)
    texts.append(joined)
    for m in CMDSUB_CAT.finditer(" ".join(rest)):
        files.append(m.group(1) or m.group(2))
    for fp in files:
        full = resolve_dir(fp, cur) if fp != "-" else None
        if full and os.path.isfile(full):
            texts.append(read_text(full, 2 * 1024 * 1024))
    if bodies:
        texts.append(bodies)
    r = Rules(entry)
    fs = []
    for t in texts:
        fs += [f for f in check_text(t, r, "outward", "gh %s %s" % (group, action or ""))
               if f["severity"] == "block" and f["kind"] != "private-path"]
    for fp in files:
        pass
    if fs:
        return [format_report(dedupe(fs), "gh %s %s for %s refused" % (group, action or "", entry["slug"]))]
    return []


def guard_shell(cmd, cwd, depth=0, exported=None):
    if depth > 4 or not reg_entries():
        return [], []
    nohd, bodies = split_heredocs(cmd)
    segs = split_segments(tokenize(preprocess(nohd)))
    cur, prev_dir, stack = cwd, cwd, []
    exp = dict(exported or {})
    deny, ctx = [], []
    for seg, before in segs:
        if before in REDIRECTS:
            if protected_path(seg[0], cur):
                deny.append("writing %s would switch off this repository's publish checks" % seg[0])
            seg = seg[1:]
            if not seg:
                continue
        for t in seg:
            for inner in cmdsubs(t):
                d2, c2 = guard_shell(inner, cur, depth + 1, exp)
                deny += d2
        word, rest, env = seg_command(seg)
        if word is None:
            exp.update(env)
            if any(k.startswith("PUBLIFY_") for k in env) and guarded(cur):
                deny.append("setting PUBLIFY_* variables is not allowed where publish checks apply")
            continue
        merged = dict(exp)
        merged.update(env)
        if word == "export":
            exp.update(env)
            if any(k.startswith("PUBLIFY_") for k in env) and guarded(cur):
                deny.append("setting PUBLIFY_* variables is not allowed where publish checks apply")
            continue
        if word == "unset":
            for x in rest:
                exp.pop(x, None)
            continue
        if word in ("cd", "pushd"):
            args = [x for x in rest if not (x.startswith("-") and x != "-")]
            tgt = args[0] if args else HOME
            new = prev_dir if tgt == "-" else resolve_dir(tgt, cur)
            if word == "pushd":
                stack.append(cur)
            prev_dir, cur = cur, new
            continue
        if word == "popd":
            prev_dir, cur = cur, (stack.pop() if stack else None)
            continue
        if any(k.startswith("PUBLIFY_") for k in env) and word != "publify" and guarded(cur):
            deny.append("setting PUBLIFY_* variables is not allowed where publish checks apply")
        if word in SHELLS:
            for i, t in enumerate(rest):
                if t.startswith("-") and not t.startswith("--") and "c" in t[1:] and i + 1 < len(rest):
                    d2, c2 = guard_shell(rest[i + 1], cur, depth + 1, merged)
                    deny += d2
                    ctx += c2
                    break
            continue
        if word == "eval":
            d2, c2 = guard_shell(" ".join(rest), cur, depth + 1, merged)
            deny += d2
            ctx += c2
            continue
        if word in MUT_ALL | MUT_LAST | MUT_INPLACE | MUT_CODE:
            for t in mutation_targets(word, rest):
                if protected_path(t, cur) or (word in MUT_CODE and HOOKS_DIRNAME in t):
                    deny.append("changing %s would switch off this repository's publish checks" % t)
        if word == "git":
            deny += check_git(rest, cur, merged, ctx, depth)
        elif word == "gh":
            deny += check_gh(rest, cur, merged, bodies)
    return list(dict.fromkeys(deny)), list(dict.fromkeys(ctx))


def string_values(obj, skip=("owner", "repo", "sha", "branch", "base", "head", "ref", "path")):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip:
                continue
            out += string_values(v, skip)
    elif isinstance(obj, list):
        for v in obj:
            out += string_values(v, skip)
    elif isinstance(obj, str):
        out.append(obj)
    return out


def guard_mcp(tool, tin):
    owner, repo = tin.get("owner"), tin.get("repo")
    if not owner or not repo:
        return [], []
    es = entries_for_slug("%s/%s" % (owner, repo))
    if not es:
        return [], []
    entry = es[0]
    short = tool.split("__")[-1]
    if short in MCP_WRITE_FILES:
        return (["%s writes files to %s/%s without the commit checks. Make the change in an armed clone and "
                 "push it with git instead." % (short, owner, repo)], [])
    fs = []
    r = Rules(entry)
    for t in string_values(tin):
        fs += check_text(t, r, "outward", short)
    blocks = [f for f in fs if f["severity"] == "block"]
    if blocks:
        return [format_report(blocks, "%s for %s refused" % (short, entry["slug"]))], []
    return [], []


def emit(harness, event, deny, ctx):
    if harness == "agy":
        # Antigravity reads `{}` (no decision) as a deny: no opinion must be empty output.
        if event == "session":
            if ctx:
                print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": ctx[0]}}]}))
            return 0
        if deny:
            print(json.dumps({"decision": "deny", "reason": "\n\n".join(deny)}))
        return 0
    hook_event = "SessionStart" if event == "session" else "PreToolUse"
    if deny:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "\n\n".join(deny)}}))
        return 0
    if ctx:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": hook_event, "additionalContext": ctx[0]}}))
    return 0


def cmd_guard(a):
    harness = a.harness
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except (ValueError, OSError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    event = a.event or ("session" if data.get("hook_event_name") == "SessionStart" else "tool")
    try:
        if event == "session":
            cwd = data.get("cwd") or (data.get("workspacePaths") or [None])[0] or os.getcwd()
            e = entry_for_dir(cwd)[0]
            return emit(harness, "session", [], [notice(e)] if e else [])
        tc = data.get("toolCall") or {}
        tool = data.get("tool_name") or tc.get("name") or ""
        tin = data.get("tool_input") or tc.get("args") or {}
        if not isinstance(tin, dict):
            tin = {}
        cwd = (tin.get("Cwd") or tin.get("cwd") or tin.get("workdir") or data.get("cwd") or
               (data.get("workspacePaths") or [None])[0] or os.getcwd())
        if tool.startswith("mcp__"):
            deny, ctx = guard_mcp(tool, tin)
        else:
            cmd = tin.get("command") or tin.get("CommandLine") or tin.get("cmd") or ""
            if isinstance(cmd, list):
                cmd = cmd[-1] if len(cmd) >= 3 and cmd[-2] in ("-lc", "-c") else " ".join(cmd)
            if not isinstance(cmd, str) or not cmd.strip():
                return emit(harness, "tool", [], [])
            deny, ctx = guard_shell(cmd, cwd)
        if deny:
            log_event("guard-deny", "%s %s: %s" % (harness, tool, deny[0]))
        return emit(harness, "tool", deny, ctx)
    except Exception as ex:  # the agent layer fails open; the git layer is the backstop
        log_event("guard-error", "%s: %r" % (harness, ex))
        return emit(harness, event, [], [])


# ----------------------------------------------------------------------------- state home

STATE_CONTEXT = """# publify state: published repositories and the names that must never reach them

Last updated: {stamp}

One job: hold what the publify checks read on this machine. Machine-local; never copied into a repository.

| Path | What it holds |
|---|---|
| `registry/<slug>@<id>.json` | one file per armed clone: its path, public identity, public and private remotes, extra terms, allow-list |
| `registry/disarmed/` | entries of clones that were disarmed (kept, never deleted) |
| `terms.txt` | private names: `block <term>` refuses, `warn <term>` reports. `word:` = whole word, `re:` = regex |
| `allow.txt` | phrases that are fine everywhere (one per line) |
| `config.json` | `harvest_dirs` (sub-folder names count as private project names), `harvest_skip`, `machine_terms`, `private_paths` (extra home-anchored paths), `tooling_dirs`, `tooling_prefixes` (extra local tool folders) |
| `guard.log` | every refusal and every stripped attribution line, one line each |
| `backups/` | harness config files as they were before `publify install` changed them |

Edit `terms.txt` and `allow.txt` by hand; `publify terms` prints what is in force. The tool and its docs live in the
publify skill (`publify doctor` prints where).
"""

TERMS_TEMPLATE = """# Private names: anything here is refused in commits, pushes, PRs, issues and releases of armed repositories.
# One per line: `block <term>` (refused) or `warn <term>` (reported). Bare terms are `block`.
# Terms of 4 characters or fewer, and `word:<term>`, match whole words only; `re:<regex>` is a regex.
# Folder names under config.json's harvest_dirs, this machine's user name and host names are added automatically.
#
# Companies and brands you work for or with:
# People (colleagues, clients, family):
# Internal systems, tools and skills:
# Machines and accounts:
"""


def cmd_init(a=None, quiet=False):
    for d in (STATE, REG_DIR, os.path.join(REG_DIR, "disarmed"), os.path.join(STATE, "backups")):
        os.makedirs(d, exist_ok=True)
    files = {"CONTEXT.md": STATE_CONTEXT.format(stamp=stamp()), "terms.txt": TERMS_TEMPLATE,
             "allow.txt": "# Phrases allowed everywhere, one per line.\n",
             "config.json": json.dumps({"harvest_dirs": list(DEFAULT_HARVEST), "harvest_skip": [], "machine_terms": True,
                                        "private_paths": [], "tooling_dirs": [], "tooling_prefixes": []},
                                       indent=2) + "\n"}
    made = []
    for n, body in files.items():
        p = os.path.join(STATE, n)
        if not os.path.exists(p):
            write_atomic(p, body)
            made.append(n)
    if not quiet:
        print("publify state: %s%s" % (STATE, (" (created " + ", ".join(made) + ")") if made else ""))
    return 0


# ----------------------------------------------------------------------------- arm / disarm

SHIM = """#!/bin/sh
# Local checks for this clone (not part of the project).
{env}P={cli}
[ -x "$P" ] || P="$(command -v publify 2>/dev/null || true)"
if [ -z "$P" ] || [ ! -x "$P" ]; then
  echo "publify: this clone is published but its checks cannot run (publify is not installed); refusing." >&2
  exit 1
fi
exec "$P" hook "$(basename "$0")" "$@"
"""
PASS = """#!/bin/sh
# Passes through to the hook this clone had before publify.
[ -x {prev} ] && exec {prev} "$@"
exit 0
"""
EXCLUDE_BEGIN = "# >>> publify (local only, not part of the project)"
EXCLUDE_END = "# <<< publify"
NOTES_BEGIN = "<!-- publify:begin (local only; never commit) -->"
NOTES_END = "<!-- publify:end -->"
DEFAULT_LOCAL_ONLY = ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", ".claude/", ".codex/", ".gemini/",
                      ".agents/", ".cursor/", ".worktrees/", ".DS_Store"]


def replace_block(text, begin, end, body):
    pat = re.compile(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", re.S)
    block = begin + "\n" + body.rstrip("\n") + "\n" + end + "\n"
    if pat.search(text):
        return pat.sub(lambda m: block, text)
    sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
    return text + sep + block


def write_shims(entry):
    d = hooks_dir(entry)
    os.makedirs(d, exist_ok=True)
    cli = cli_path()
    envline = ""
    if os.path.realpath(STATE) != os.path.realpath(DEFAULT_STATE):
        envline = "PUBLIFY_HOME=%s; export PUBLIFY_HOME\n" % shlex.quote(STATE)
    written = []
    for h in OWN_HOOKS:
        p = os.path.join(d, h)
        with open(p, "w") as f:
            f.write(SHIM.format(env=envline, cli=shlex.quote(cli)))
        os.chmod(p, 0o755)
        written.append(h)
    prev = entry.get("prev_hooks_dir")
    if prev and os.path.isdir(prev) and os.path.realpath(prev) != os.path.realpath(d):
        for h in STD_HOOKS:
            src = os.path.join(prev, h)
            if os.path.isfile(src) and os.access(src, os.X_OK):
                p = os.path.join(d, h)
                with open(p, "w") as f:
                    f.write(PASS.format(prev=shlex.quote(src)))
                os.chmod(p, 0o755)
                written.append(h + " (pass-through)")
    return written


def github_https(norm):
    return norm.startswith("github.com/") and len(norm.split("/")) == 3


def cmd_arm(a):
    cmd_init(quiet=True)
    top, cd = git_dirs(a.path)
    if not cd:
        eprint("publify: %s is not inside a git work tree" % a.path)
        return 2
    existing = entry_for_common(cd) or {}
    tmpl = {}
    if a.adopt:
        es = [e for e in reg_entries() if e.get("slug") == a.adopt]
        if not es:
            eprint("publify: no armed repository named %s to adopt settings from (publify status lists them)" % a.adopt)
            return 2
        tmpl = es[0]
    base = dict(tmpl)
    base.update(existing)
    rc, cur_name, _ = git(["config", "--local", "--get", "user.name"], top)
    rc, cur_email, _ = git(["config", "--local", "--get", "user.email"], top)
    ident = dict(base.get("identity") or {})
    if a.name:
        ident["name"] = a.name
    if a.email:
        ident["email"] = a.email
    ident.setdefault("name", cur_name.strip())
    ident.setdefault("email", cur_email.strip())
    if not ident.get("name") or not ident.get("email"):
        eprint("publify: give the public identity: --name <github login or name> --email <address>")
        eprint("  (GitHub's private form is <id>+<login>@users.noreply.github.com: gh api users/<login> --jq .id)")
        return 2
    pub = list(dict.fromkeys([norm_remote(u) for u in (a.public_remote or [])] + base.get("public_remotes", [])))
    if not pub:
        eprint("publify: name the public remote: --public-remote <url> (the repository the world will see)")
        return 2
    priv = list(dict.fromkeys([norm_remote(u) for u in (a.private_remote or [])] + base.get("private_remotes", [])))
    priv = [p for p in priv if p not in pub]
    slug = a.slug or existing.get("slug") or tmpl.get("slug") or remote_slug(pub[0]).split("/")[-1]
    gh_user = a.gh_user or base.get("gh_user") or (remote_slug(pub[0]).split("/")[0] if github_https(pub[0]) else "")
    self_names = set(base.get("self_names", [])) | {os.path.basename(top), slug} | {
        remote_slug(p).split("/")[-1] for p in pub} | set(a.self_name or [])
    entry = {
        "version": 1, "slug": slug, "root": top, "git_common_dir": cd, "identity": ident, "gh_user": gh_user,
        "public_remotes": pub, "private_remotes": priv,
        "terms": sorted(set(base.get("terms", [])) | set(a.term or [])),
        "warn_terms": sorted(set(base.get("warn_terms", [])) | set(a.warn_term or [])),
        "allow": sorted(set(base.get("allow", [])) | set(a.allow or [])),
        "allow_paths": sorted(set(base.get("allow_paths", [])) | set(a.allow_path or [])),
        "self_names": sorted(n for n in self_names if n),
        "utc": (not a.no_utc) if a.no_utc else base.get("utc", True),
        "ocr_on_push": base.get("ocr_on_push", True) if not a.no_ocr else False,
        "ocr_on_commit": base.get("ocr_on_commit", False),
        "local_notes": base.get("local_notes", "CLAUDE.md"),
        "local_only": sorted(set(base.get("local_only", DEFAULT_LOCAL_ONLY)) | set(a.local_only or [])),
        "armed_at": existing.get("armed_at") or now_utc(), "updated_at": now_utc(),
    }
    want = os.path.join(cd, HOOKS_DIRNAME)
    rc, local_hp, _ = git(["config", "--local", "--get", "core.hooksPath"], top)
    rc, eff_hp, _ = git(["config", "--get", "core.hooksPath"], top)
    if os.path.realpath(eff_hp.strip() or "/nonexistent") == os.path.realpath(want):
        entry["prev_hooks_dir"] = existing.get("prev_hooks_dir", os.path.join(cd, "hooks"))
        entry["prev_hooks_local"] = existing.get("prev_hooks_local")
    else:
        hp = eff_hp.strip()
        entry["prev_hooks_dir"] = (hp if os.path.isabs(hp) else os.path.join(top, hp)) if hp else os.path.join(cd, "hooks")
        entry["prev_hooks_local"] = local_hp.strip() or None
    if a.dry_run:
        print(json.dumps(entry, indent=2, sort_keys=True))
        return 0
    if existing.get("_file") and os.path.basename(existing["_file"]) != os.path.basename(save_entry(entry)):
        os.replace(existing["_file"], os.path.join(REG_DIR, "disarmed", os.path.basename(existing["_file"])))
    reg_path = save_entry(entry)
    steps = ["registry: " + reg_path]
    git(["config", "user.name", ident["name"]], top)
    git(["config", "user.email", ident["email"]], top)
    steps.append("git identity: %s <%s>" % (ident["name"], ident["email"]))
    shims = write_shims(entry)
    git(["config", "core.hooksPath", want], top)
    steps.append("checks: %s (%s)" % (want, ", ".join(shims)))
    exc = os.path.join(cd, "info", "exclude")
    old = read_text(exc) if os.path.isfile(exc) else ""
    write_atomic(exc, replace_block(old, EXCLUDE_BEGIN, EXCLUDE_END, "\n".join(entry["local_only"])))
    steps.append("local-only names: " + exc)
    cs = os.path.join(top, ".claude", "settings.local.json")
    try:
        cur = json.loads(read_text(cs)) if os.path.isfile(cs) else {}
    except ValueError:
        cur = {}
    cur["attribution"] = {"commit": "", "pr": "", "sessionUrl": False}
    write_atomic(cs, json.dumps(cur, indent=2) + "\n")
    steps.append("Claude Code attribution off: " + cs)
    notes = os.path.join(top, entry["local_notes"])
    rc, tracked, _ = git(["ls-files", "--error-unmatch", entry["local_notes"]], top)
    if rc == 0:
        steps.append("NOT written: %s is tracked; untrack it first (git rm --cached %s)" % (
            entry["local_notes"], entry["local_notes"]))
    else:
        body = ("## Published repository\n\n" + notice(entry).replace("publify: this repository", "This repository", 1) +
                "\n\nCheck prose before committing it: `publify check-text --repo . <file>`.")
        old = read_text(notes) if os.path.isfile(notes) else ""
        write_atomic(notes, replace_block(old, NOTES_BEGIN, NOTES_END, body))
        steps.append("local agent notes: " + notes)
    if gh_user:
        for n, u in remotes(top).items():
            nu = norm_remote(u)
            if nu in pub and github_https(nu) and u.startswith("https://"):
                key = "credential.%s.helper" % u
                rc, have_h, _ = git(["config", "--get-all", key], top)
                helper = ("!f() { test \"$1\" = get && echo username=%s && echo password=$(gh auth token --user %s); }; f"
                          % (gh_user, gh_user))
                if helper not in have_h:
                    git(["config", "--unset-all", key], top)
                    git(["config", key, ""], top)
                    git(["config", "--add", key, helper], top)
                    git(["config", "credential.useHttpPath", "true"], top)
                    steps.append("pushes to %s authenticate as %s" % (u, gh_user))
    log_event("armed", "%s %s" % (slug, top))
    print("publify: armed %s (%s)" % (slug, top))
    for s in steps:
        print("  - " + s)
    probs = integrity(entry)
    if probs:
        print("  ! " + "; ".join(probs))
        return 1
    print("  next: publify scan %s   (and publify install once per machine for the agent guard)" % shlex.quote(top))
    return 0


def cmd_disarm(a):
    e, top, cd = entry_for_dir(a.path)
    if not e:
        eprint("publify: %s is not armed" % a.path)
        return 2
    if e.get("prev_hooks_local"):
        git(["config", "core.hooksPath", e["prev_hooks_local"]], top)
    else:
        git(["config", "--unset", "core.hooksPath"], top)
    d = hooks_dir(e)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if os.path.isdir(d):
        os.replace(d, d + ".disarmed-" + ts)
    os.makedirs(os.path.join(REG_DIR, "disarmed"), exist_ok=True)
    os.replace(e["_file"], os.path.join(REG_DIR, "disarmed", os.path.basename(e["_file"]) + "." + ts))
    log_event("disarmed", "%s %s" % (e["slug"], top))
    print("publify: disarmed %s. Kept: git identity, .git/info/exclude block, local notes, Claude attribution "
          "setting (remove by hand if wanted)." % e["slug"])
    return 0


def cmd_status(a):
    es = reg_entries()
    if not es:
        print("publify: no armed repositories (%s)" % REG_DIR)
        return 0
    bad = 0
    for e in es:
        probs = integrity(e) if os.path.isdir(e.get("root", "")) else ["clone missing"]
        bad += bool(probs)
        print("%-24s %s  as %s <%s>  -> %s  %s" % (e["slug"], e["root"], e["identity"]["name"], e["identity"]["email"],
                                                 ", ".join(e.get("public_remotes", [])),
                                                 "OK" if not probs else "BROKEN: " + "; ".join(probs)))
    return 1 if bad else 0


# ----------------------------------------------------------------------------- install the agent guard into every harness

def harness_targets():
    t = []
    for d in sorted(glob.glob(os.path.join(HOME, ".claude")) + glob.glob(os.path.join(HOME, ".claude-*"))):
        s = os.path.join(d, "settings.json")
        if os.path.isfile(s) and not os.path.islink(d) and (os.path.isdir(os.path.join(d, "projects")) or
                                                             os.path.isdir(os.path.join(d, "plugins"))):
            t.append(("claude", s))
    for d in sorted(glob.glob(os.path.join(HOME, ".codex")) + glob.glob(os.path.join(HOME, ".codex-*"))):
        if os.path.isfile(os.path.join(d, "config.toml")):
            t.append(("codex", os.path.join(d, "hooks.json")))
    if os.path.isdir(os.path.join(HOME, ".gemini", "config")):
        t.append(("agy", os.path.join(HOME, ".gemini", "config", "hooks.json")))
    return t


def ours(group):
    return any("publify" in (h.get("command") or "") and " guard" in (h.get("command") or "")
               for h in group.get("hooks", []) if isinstance(h, dict))


def install_into(kind, path, cli, remove=False):
    try:
        data = json.loads(read_text(path)) if os.path.isfile(path) else {}
    except ValueError:
        return "skipped (not valid JSON): " + path
    before = json.dumps(data, sort_keys=True)
    q = shlex.quote(cli)
    if kind == "agy":
        data.pop("publify", None)
        if not remove:
            data["publify"] = {
                "PreToolUse": [{"matcher": "run_command",
                                "hooks": [{"type": "command", "command": q + " guard --harness agy", "timeout": 15}]}],
                "SessionStart": [{"type": "command", "command": q + " guard --harness agy --event session",
                                  "timeout": 10}]}
    else:
        h = data.setdefault("hooks", {})
        cmd = q + " guard --harness " + kind
        shell = "Bash" if kind == "claude" else "Bash|shell|shell_command|local_shell|exec_command|unified_exec"
        want = {} if remove else {
            "PreToolUse": [{"matcher": shell, "hooks": [{"type": "command", "command": cmd, "timeout": 15}]},
                           {"matcher": "^mcp__.*github.*__", "hooks": [{"type": "command", "command": cmd,
                                                                        "timeout": 15}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": cmd + " --event session", "timeout": 10}]}]}
        for ev in ("PreToolUse", "SessionStart"):
            todo = list(want.get(ev, []))
            new = []
            for g in h.get(ev, []):
                if isinstance(g, dict) and ours(g):
                    if todo:
                        new.append(todo.pop(0))  # replace in place: other groups keep their index
                else:
                    new.append(g)
            h[ev] = new + todo
        for ev in ("PreToolUse", "SessionStart"):
            if not h.get(ev):
                h.pop(ev, None)
    if json.dumps(data, sort_keys=True) == before:
        return "unchanged: " + path
    if os.path.isfile(path):
        bdir = os.path.join(STATE, "backups", datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.makedirs(bdir, exist_ok=True)
        shutil.copy2(path, os.path.join(bdir, path.strip("/").replace("/", "__")))
    write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return ("removed from: " if remove else "installed in: ") + path


def cmd_install(a, remove=False):
    cmd_init(quiet=True)
    link = os.path.join(HOME, ".local", "bin", "publify")
    target = os.path.join(SCRIPTS_DIR, "publify")
    msgs = []
    if not remove:
        if os.path.islink(link) or not os.path.exists(link):
            if os.path.realpath(link) != os.path.realpath(target):
                if a.dry_run:
                    msgs.append("would link %s -> %s" % (link, target))
                else:
                    os.makedirs(os.path.dirname(link), exist_ok=True)
                    if os.path.islink(link):
                        os.unlink(link)
                    os.symlink(target, link)
                    msgs.append("linked %s -> %s" % (link, target))
        else:
            eprint("publify: %s exists and is not a link; leaving it" % link)
    cli = link if (os.path.exists(link) or not a.dry_run) else target
    for kind, path in harness_targets():
        msgs.append(("would update (%s): %s" % (kind, path)) if a.dry_run else install_into(kind, path, cli, remove))
    for m in msgs:
        print("  " + m)
    if not remove and not a.dry_run:
        print("  Codex runs a new hook only after it is reviewed: start codex once and approve the publify hook\n"
              "  when it asks (the git checks protect armed repositories meanwhile).")
    return 0


# ----------------------------------------------------------------------------- doctor, terms, scan, check-text

def codex_trusted(hooks_json):
    cfg = os.path.join(os.path.dirname(hooks_json), "config.toml")
    try:
        data = json.loads(read_text(hooks_json))
        toml = read_text(cfg)
    except (OSError, ValueError):
        return None
    res = []
    for ev, key in (("PreToolUse", "pre_tool_use"), ("SessionStart", "session_start")):
        for i, g in enumerate(data.get("hooks", {}).get(ev, [])):
            if ours(g):
                res.append('"%s:%s:%d:0"' % (hooks_json, key, i) in toml)
    return all(res) if res else None


def cmd_doctor(a):
    ok = True
    print("publify %s  skill: %s  state: %s" % (VERSION, SKILL_DIR, STATE))
    for t, need in (("git", True), ("gh", False), ("exiftool", False), ("tesseract", False), ("ffmpeg", False),
                    ("pdftotext", False), ("gitleaks", False), ("qpdf", False)):
        p = shutil.which(t)
        print("  %-10s %s%s" % (t, p or "MISSING", "" if p or not need else "  (required)"))
        ok = ok and (bool(p) or not need)
    link = os.path.join(HOME, ".local", "bin", "publify")
    print("  launcher   %s" % (os.path.realpath(link) if os.path.exists(link) else "MISSING (publify install)"))
    for kind, path in harness_targets():
        try:
            data = json.loads(read_text(path)) if os.path.isfile(path) else {}
        except ValueError:
            data = {}
        if kind == "agy":
            inst = "publify" in data
        else:
            inst = any(ours(g) for ev in data.get("hooks", {}).values() for g in ev if isinstance(g, dict))
        extra = ""
        if kind == "codex" and inst:
            tr = codex_trusted(path)
            extra = "" if tr else "  (installed, waiting for review in Codex)"
        print("  guard %-6s %s  %s%s" % (kind, "yes" if inst else "NO ", path, extra))
        ok = ok and inst
    es = reg_entries()
    if a.path:
        e = entry_for_dir(a.path)[0]
        es = [e] if e else []
        if not e:
            print("  %s is not armed" % a.path)
    for e in es:
        probs = integrity(e) if os.path.isdir(e.get("root", "")) else ["clone missing"]
        print("  armed %-18s %s" % (e["slug"], "OK" if not probs else "BROKEN: " + "; ".join(probs)))
        ok = ok and not probs
        if a.github and e.get("gh_user") and have("gh"):
            for r in e.get("public_remotes", []):
                if not github_https(r):
                    continue
                s = remote_slug(r)
                rc, tok, _ = runs(["gh", "auth", "token", "--user", e["gh_user"]], timeout=20)
                env = dict(os.environ, GH_TOKEN=tok.strip()) if rc == 0 else None
                rc, out, err = runs(["gh", "api", "repos/%s/contributors" % s, "--jq", ".[].login"], env=env, timeout=30)
                others = [x for x in out.split() if x and x != e["gh_user"]]
                print("    github %s contributors: %s%s" % (s, " ".join(out.split()) or "(none yet)",
                                                          "  <- not only %s" % e["gh_user"] if others else ""))
                ok = ok and not others
    return 0 if ok else 1


def cmd_terms(a):
    e = entry_for_dir(a.repo)[0] if a.repo else None
    r = Rules(e)
    for lab, rx, src in r.block:
        print("block  %-36s %s" % (lab, src))
    for lab, rx, src in r.warn:
        print("warn   %-36s %s" % (lab, src))
    return 0


def cmd_scan(a):
    root = os.path.realpath(a.path)
    e = entry_for_dir(root)[0]
    rules = Rules(e)
    for t in a.term or []:
        rules.block.append((t, term_regex(t), "--term"))
    fs = scan_tree(root, rules, e, tracked_only=not a.worktree, ocr=not a.no_ocr, history=not a.no_history,
                   since=a.since)
    if a.json:
        write_atomic(a.json, json.dumps(fs, indent=2) + "\n")
    print(format_report(fs, "scan of %s" % root))
    return 1 if any(f["severity"] == "block" for f in fs) else 0


def cmd_check_text(a):
    e = entry_for_dir(a.repo)[0] if a.repo else None
    rules = Rules(e)
    fs = []
    for f in a.files or ["-"]:
        txt = sys.stdin.read() if f == "-" else read_text(f)
        fs += check_text(txt, rules, a.mode, "stdin" if f == "-" else f)
    print(format_report(fs, "check"))
    return 1 if any(x["severity"] == "block" for x in fs) else 0


# ----------------------------------------------------------------------------- fixing tools

def cmd_strip_meta(a):
    rc_all = 0
    for f in a.files:
        ext = os.path.splitext(f)[1].lower()
        if ext in VIDEO_EXT | AUDIO_EXT and have("ffmpeg"):
            tmp = f + ".publify-tmp" + ext
            rc, _, err = runs(["ffmpeg", "-v", "error", "-y", "-i", f, "-map", "0", "-map_metadata", "-1",
                               "-map_chapters", "-1", "-c", "copy", "-fflags", "+bitexact", tmp], timeout=600)
            if rc == 0:
                os.replace(tmp, f)
            else:
                eprint("publify: ffmpeg failed on %s: %s" % (f, err.strip()[:200]))
                rc_all = 1
                continue
        elif ext in PDF_EXT and have("exiftool"):
            runs(["exiftool", "-q", "-all:all=", "-overwrite_original", f], timeout=120)
            if have("qpdf"):
                tmp = f + ".publify-tmp.pdf"
                if runs(["qpdf", "--linearize", f, tmp], timeout=300)[0] in (0, 3):
                    os.replace(tmp, f)
        elif have("exiftool"):
            rc, _, err = runs(["exiftool", "-q", "-all=", "-tagsfromfile", "@", "-Orientation", "-ICC_Profile",
                               "-overwrite_original", f], timeout=120)
            if rc != 0:
                runs(["exiftool", "-q", "-all=", "-overwrite_original", f], timeout=120)
        else:
            eprint("publify: exiftool is needed to strip %s" % f)
            rc_all = 1
            continue
        left = [x for x in meta_findings(f, f, Rules(entry_for_dir(os.path.dirname(os.path.abspath(f)))[0]))
                if x["severity"] == "block"]
        print("  %s: %s" % (f, "clean" if not left else "still has: " + ", ".join(x["match"] for x in left)))
        rc_all = rc_all or bool(left)
    return rc_all


def utc_env(entry, at, ct):
    env = dict(os.environ)
    i = entry["identity"]
    env.update({"GIT_AUTHOR_NAME": i["name"], "GIT_AUTHOR_EMAIL": i["email"], "GIT_COMMITTER_NAME": i["name"],
                "GIT_COMMITTER_EMAIL": i["email"], "GIT_AUTHOR_DATE": "%s +0000" % at,
                "GIT_COMMITTER_DATE": "%s +0000" % ct})
    return env


def cmd_fresh_root(a):
    e, top, cd = entry_for_dir(a.path)
    if not top:
        eprint("publify: %s is not inside a git work tree" % a.path)
        return 2
    if not e:
        if not (a.name and a.email):
            eprint("publify: arm the repository first, or pass --name and --email")
            return 2
        e = {"identity": {"name": a.name, "email": a.email}}
    rc, tree, err = git(["rev-parse", a.from_ref + "^{tree}"], top)
    if rc != 0:
        eprint("publify: no such ref %s" % a.from_ref)
        return 2
    msg = a.message if a.message else read_text(a.file)
    msg, _ = strip_attribution(msg)
    now = str(int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
    rc, sha, err = git(["commit-tree", tree.strip(), "-F", "-"], top, data=msg, env=utc_env(e, now, now))
    if rc != 0:
        eprint("publify: commit-tree failed: " + err.strip())
        return 1
    sha = sha.strip()
    rc, _, err = git(["branch", a.branch, sha], top)
    if rc != 0:
        eprint("publify: could not create branch %s: %s" % (a.branch, err.strip()))
        return 1
    rc, t2, _ = git(["rev-parse", sha + "^{tree}"], top)
    same = t2.strip() == tree.strip()
    print("publify: %s = %s, one parentless commit as %s <%s>, dated %s +0000; same tree as %s: %s" % (
        a.branch, sha[:10], e["identity"]["name"], e["identity"]["email"], now, a.from_ref, "yes" if same else "NO"))
    return 0 if same else 1


def cmd_repair(a):
    e, top, cd = entry_for_dir(a.path)
    if not e:
        eprint("publify: %s is not armed" % a.path)
        return 2
    rc, head, _ = git(["rev-parse", "HEAD"], top)
    head = head.strip()
    rc, branch, _ = git(["symbolic-ref", "-q", "HEAD"], top)
    branch = branch.strip()
    if a.range:
        rc, out, err = git(["rev-list", "--reverse", "--topo-order", a.range], top)
    else:
        pubnames = [n for n, u in remotes(top).items() if norm_remote(u) in e.get("public_remotes", [])]
        args = ["rev-list", "--reverse", "--topo-order", "HEAD"]
        if pubnames:
            args += ["--not"] + ["--remotes=" + n for n in pubnames]
        rc, out, err = git(args, top)
    commits = out.split()
    if not commits:
        print("publify: nothing to repair (every commit on this branch is already on the public remote)")
        return 0
    rules = Rules(e)
    mapping, changed = {}, 0
    for c in commits:
        rc, rec, _ = git(["show", "-s", "--format=%T%x1f%P%x1f%at%x1f%ct%x1f%B", c], top)
        tree, parents, at, ct, msg = rec.split("\x1f", 4)
        new_msg, removed = strip_attribution(msg)
        ps = []
        for p in parents.split():
            ps += ["-p", mapping.get(p, p)]
        rc, sha, err = git(["commit-tree", tree] + ps + ["-F", "-"], top, data=new_msg, env=utc_env(e, at, ct))
        if rc != 0:
            eprint("publify: commit-tree failed on %s: %s" % (c[:10], err.strip()))
            return 1
        mapping[c] = sha.strip()
        changed += mapping[c] != c
        for f in check_text(new_msg, rules, "message", "commit " + c[:10]):
            if f["severity"] == "block":
                eprint("publify: %s still names %r in its message: reword it (git rebase -i) after repair" % (
                    c[:10], f["match"]))
    new_head = mapping.get(head, head)
    if head not in mapping:
        eprint("publify: the range does not end at HEAD; repair rewrites the current branch only. Nothing changed.")
        return 1
    if a.dry_run:
        print("publify: would rewrite %d of %d commits; HEAD %s -> %s" % (changed, len(commits), head[:10], new_head[:10]))
        return 0
    if branch:
        git(["update-ref", "-m", "publify repair", branch, new_head, head], top)
    else:
        git(["update-ref", "--no-deref", "HEAD", new_head, head], top)
    print("publify: rewrote %d of %d unpushed commits as %s <%s>, UTC dates, attribution removed; HEAD %s -> %s" % (
        changed, len(commits), e["identity"]["name"], e["identity"]["email"], head[:10], new_head[:10]))
    return 0


def cmd_verify(a):
    target = a.target
    e = None
    if os.path.isdir(target):
        e, top, cd = entry_for_dir(target)
        if not e:
            eprint("publify: %s is not armed; give a URL or arm it" % target)
            return 2
        url = "https://" + e["public_remotes"][0]
    else:
        url = target
        es = entries_for_remote(norm_remote(url))
        e = es[0] if es else None
    work = a.clone_dir or tempfile.mkdtemp(prefix="publify-verify-")
    dest = os.path.join(work, "clone")
    cmd = ["git"]
    if e and e.get("gh_user") and url.startswith("https://github.com/"):
        cmd += ["-c", "credential.helper=", "-c", "credential.helper=!f() { test \"$1\" = get && echo username=%s && "
                "echo password=$(gh auth token --user %s); }; f" % (e["gh_user"], e["gh_user"])]
    rc, _, err = runs(cmd + ["clone", "-q", url, dest], timeout=600)
    if rc != 0:
        eprint("publify: clone failed: " + err.strip()[:300])
        return 1
    rules = Rules(e)
    fs = scan_tree(dest, rules, e, tracked_only=True, ocr=not a.no_ocr, history=True)
    if e:
        rc, so, _ = git(["log", "--all", "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce"], dest)
        for line in so.splitlines():
            h, an, ae, cn, ce = line.split("\x1f")
            for n, em in ((an, ae), (cn, ce)):
                if not ident_ok(e, n, em):
                    fs.append(finding("block", "public:identity", "%s <%s>" % (n, em), "commit " + h[:10]))
    fs = dedupe(fs)
    print(format_report(fs, "public clone of %s (%s)" % (url, dest)))
    if a.build:
        rc, out, err = runs(["/bin/sh", "-c", a.build], cwd=dest, timeout=3600)
        print("  build in the fresh clone: %s" % ("OK" if rc == 0 else "FAILED (exit %d)\n%s" % (rc, (out + err)[-2000:])))
        if rc != 0:
            return 1
    return 1 if any(f["severity"] == "block" for f in fs) else 0


# ----------------------------------------------------------------------------- command line

def main(argv=None):
    p = argparse.ArgumentParser(prog="publify", description="Publish a project as one public author and keep it "
                                "clean: scan, arm, guard, repair, verify.")
    p.add_argument("--version", action="version", version="publify " + VERSION)
    sp = p.add_subparsers(dest="cmd")
    s = sp.add_parser("init", help="create the state home")
    s.set_defaults(fn=cmd_init)
    s = sp.add_parser("scan", help="report every private or authorship trace in a tree and its history")
    s.add_argument("path")
    s.add_argument("--worktree", action="store_true", help="include untracked, not-ignored files")
    s.add_argument("--since", help="history from this ref only")
    s.add_argument("--no-history", action="store_true")
    s.add_argument("--no-ocr", action="store_true", help="skip reading text inside images and videos")
    s.add_argument("--term", action="append", help="an extra private term for this run")
    s.add_argument("--json", help="also write the findings as JSON here")
    s.set_defaults(fn=cmd_scan)
    s = sp.add_parser("arm", help="publish-protect a clone: identity, git checks, local-only names, agent notes")
    s.add_argument("path")
    s.add_argument("--name")
    s.add_argument("--email")
    s.add_argument("--gh-user")
    s.add_argument("--public-remote", action="append")
    s.add_argument("--private-remote", action="append")
    s.add_argument("--slug")
    s.add_argument("--adopt", help="copy settings from an already armed repository (another clone of it)")
    s.add_argument("--term", action="append", help="a private term for this repository only")
    s.add_argument("--warn-term", action="append")
    s.add_argument("--allow", action="append", help="a phrase that is fine in this repository")
    s.add_argument("--allow-path", action="append", help="a tracked path the tooling-file rule should accept")
    s.add_argument("--self-name", action="append", help="another name of this project")
    s.add_argument("--local-only", action="append", help="another name to keep out of git (info/exclude)")
    s.add_argument("--no-utc", action="store_true", help="keep local time zones on commits")
    s.add_argument("--no-ocr", action="store_true", help="do not read text inside pushed images")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_arm)
    s = sp.add_parser("disarm", help="restore a clone's previous hooks; keeps its records")
    s.add_argument("path")
    s.set_defaults(fn=cmd_disarm)
    s = sp.add_parser("status", help="list armed clones and whether their checks are intact")
    s.set_defaults(fn=cmd_status)
    s = sp.add_parser("doctor", help="tools, harness hooks, armed clones")
    s.add_argument("path", nargs="?")
    s.add_argument("--github", action="store_true", help="also ask GitHub who it lists as contributors")
    s.set_defaults(fn=cmd_doctor)
    s = sp.add_parser("install", help="register the agent guard in every Claude Code, Codex and Antigravity config")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=lambda a: cmd_install(a))
    s = sp.add_parser("uninstall", help="remove the agent guard from every harness config")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=lambda a: cmd_install(a, remove=True))
    s = sp.add_parser("terms", help="print the private terms in force")
    s.add_argument("--repo")
    s.set_defaults(fn=cmd_terms)
    s = sp.add_parser("check-text", help="check prose before it is committed or posted")
    s.add_argument("files", nargs="*")
    s.add_argument("--repo")
    s.add_argument("--mode", default="content", choices=["content", "message", "outward", "scan"])
    s.set_defaults(fn=cmd_check_text)
    s = sp.add_parser("strip-meta", help="remove metadata from images, video, audio and PDFs in place")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_strip_meta)
    s = sp.add_parser("fresh-root", help="one parentless commit of a ref's tree, as the public identity, in UTC")
    s.add_argument("path")
    s.add_argument("--from", dest="from_ref", required=True)
    s.add_argument("--branch", required=True)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("-m", "--message")
    g.add_argument("-F", "--file")
    s.add_argument("--name")
    s.add_argument("--email")
    s.set_defaults(fn=cmd_fresh_root)
    s = sp.add_parser("repair", help="rewrite unpushed commits: public identity, UTC dates, no attribution")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--range", help="A..B instead of everything not yet on the public remote")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_repair)
    s = sp.add_parser("verify", help="clone the public repository fresh and audit what the world sees")
    s.add_argument("target", help="an armed clone or a URL")
    s.add_argument("--clone-dir")
    s.add_argument("--build", help="a command to run in the fresh clone (e.g. its build or tests)")
    s.add_argument("--no-ocr", action="store_true")
    s.set_defaults(fn=cmd_verify)
    s = sp.add_parser("hook", help="(called by the git checks)")
    s.add_argument("name")
    s.add_argument("args", nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_hook)
    s = sp.add_parser("guard", help="(called by the agent hooks)")
    s.add_argument("--harness", choices=["claude", "codex", "agy"], default="claude")
    s.add_argument("--event", choices=["session", "tool"])
    s.set_defaults(fn=cmd_guard)
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        p.print_help()
        return 0
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
