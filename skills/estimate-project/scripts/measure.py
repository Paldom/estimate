#!/usr/bin/env python3
"""Measure a codebase: size, control flow, coupling, scope counts, maintainability, delivery.

Part of the estimate-project skill. Standard library only. Read-only on the target:
files are parsed as text (Python through `ast.parse`), never imported or executed.
Symlinks, binaries, files over 1 MB and likely secret files are skipped. Git is asked
for counts only, and no author name or address is ever written out.

Usage:
    measure.py <repo> [--out estimation/metrics.json] [--set key=value ...]
               [--note key=rule ...] [--exclude GLOB ...] [--since DATE] [--reviewed]
               [--no-git] [--timeout SECONDS]
    measure.py --self-test

Exit codes: 0 ok, 1 self-test failure, 2 usage error, unreadable target or timeout.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import math
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

TOOL_VERSION = "1.0.0"
MAX_BYTES = 1_000_000
MAX_FILES = 60_000
LARGE_FILE_SLOC = 500
DUP_WINDOW = 10
EVIDENCE_CAP = 8
# Command-line config beats a repository's own: an untrusted checkout cannot make
# git run a file-system monitor, a hook or a pager while we list files and read history.
GIT = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
GIT_ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
USE_GIT = True
try:
    CONTRACT = json.loads(
        (Path(__file__).resolve().parent.parent / "assets" / "contract.json").read_text("utf-8")
    )
except (OSError, ValueError) as exc:
    sys.exit(f"error: assets/contract.json next to scripts/ is missing or unreadable ({exc})")
SCOPE_WEIGHTS = CONTRACT["scope_weights"]
ACI = CONTRACT["aci"]
MEASURED_KEYS = [k for g in CONTRACT["measured_groups"] for k in CONTRACT["metric_groups"][g]]

# --- languages -------------------------------------------------------------------
# extension -> (language, comment style). CODE counts as production; MARKUP does not.
CODE = {
    ".ts": ("TypeScript", "c"),
    ".tsx": ("TypeScript", "c"),
    ".mts": ("TypeScript", "c"),
    ".cts": ("TypeScript", "c"),
    ".js": ("JavaScript", "c"),
    ".jsx": ("JavaScript", "c"),
    ".mjs": ("JavaScript", "c"),
    ".cjs": ("JavaScript", "c"),
    ".py": ("Python", "py"),
    ".go": ("Go", "c"),
    ".java": ("Java", "c"),
    ".kt": ("Kotlin", "c"),
    ".kts": ("Kotlin", "c"),
    ".cs": ("C#", "c"),
    ".php": ("PHP", "c"),
    ".rs": ("Rust", "rust"),
    ".swift": ("Swift", "c"),
    ".c": ("C", "c"),
    ".h": ("C", "c"),
    ".cpp": ("C++", "c"),
    ".cc": ("C++", "c"),
    ".cxx": ("C++", "c"),
    ".hpp": ("C++", "c"),
    ".hh": ("C++", "c"),
    ".scala": ("Scala", "c"),
    ".dart": ("Dart", "c"),
    ".groovy": ("Groovy", "c"),
    ".m": ("Objective-C", "c"),
    ".mm": ("Objective-C", "c"),
    ".rb": ("Ruby", "hash"),
    ".sh": ("Shell", "hash"),
    ".bash": ("Shell", "hash"),
    ".zsh": ("Shell", "hash"),
    ".ps1": ("PowerShell", "hash"),
    ".r": ("R", "hash"),
    ".ex": ("Elixir", "hash"),
    ".exs": ("Elixir", "hash"),
    ".pl": ("Perl", "hash"),
    ".sql": ("SQL", "sql"),
    ".lua": ("Lua", "sql"),
    ".vue": ("Vue", "html"),
    ".svelte": ("Svelte", "html"),
}
MARKUP = {
    ".css": ("CSS", "c"),
    ".scss": ("SCSS", "c"),
    ".sass": ("Sass", "c"),
    ".less": ("Less", "c"),
    ".html": ("HTML", "html"),
    ".htm": ("HTML", "html"),
    ".xml": ("XML", "html"),
    ".md": ("Markdown", "none"),
    ".mdx": ("Markdown", "none"),
    ".rst": ("reStructuredText", "none"),
    ".yaml": ("YAML", "hash"),
    ".yml": ("YAML", "hash"),
    ".toml": ("TOML", "hash"),
    ".ini": ("INI", "hash"),
    ".cfg": ("INI", "hash"),
    ".properties": ("Properties", "hash"),
    ".json": ("JSON", "none"),
    ".tf": ("HCL", "hash"),
    ".hcl": ("HCL", "hash"),
    ".prisma": ("Prisma", "c"),
    ".graphql": ("GraphQL", "hash"),
    ".gql": ("GraphQL", "hash"),
    ".proto": ("Protobuf", "c"),
}
MARKUP_NAMES = {
    "Dockerfile": ("Dockerfile", "hash"),
    "Makefile": ("Makefile", "hash"),
    "Jenkinsfile": ("Groovy", "c"),
    "Procfile": ("Procfile", "hash"),
    "Gemfile": ("Ruby", "hash"),
}
# How functions are found. C_STYLE: `name(args) {` plus the arrow token. KEYWORD: the
# body must follow the language's function keyword, because control statements there
# take no parentheses (`if ready() {` would otherwise read as a function `ready`).
C_STYLE = {"TypeScript", "JavaScript", "Java", "C#", "C", "C++", "Dart", "Groovy"}
ARROW = {"TypeScript": "=>", "JavaScript": "=>", "C#": "=>", "Dart": "=>", "Java": "->"}
KEYWORD = {
    "Go": "func",
    "Rust": "fn",
    "Swift": "func|init|deinit",
    "Kotlin": "fun|constructor|init",
    "PHP": "function",
    "Scala": "def",
}
GRAPH_LANGS = {"TypeScript", "JavaScript", "Python", "Vue", "Svelte"}
JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")

EXCLUDED_DIRS = {
    "node_modules",
    "bower_components",
    "vendor",
    "third_party",
    "dist",
    "build",
    "out",
    "target",
    "coverage",
    "htmlcov",
    "__pycache__",
    "venv",
    "site-packages",
    "Pods",
    "DerivedData",
    "estimation",
}
CI_DOT_DIRS = {".github", ".circleci", ".buildkite", ".teamcity"}
EXCLUDED_FILE = re.compile(
    r"(?:^|/)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Pipfile\.lock"
    r"|Cargo\.lock|composer\.lock|Gemfile\.lock|go\.sum|uv\.lock|bun\.lockb?)$"
    r"|\.(?:min\.(?:js|css)|map|snap|bundle\.js|d\.ts|pb\.go|g\.dart|designer\.cs)$"
    r"|_pb2(?:_grpc)?\.py$"
)
# Never opened: real env files and key material. Env *templates* are fine.
SECRET_FILE = re.compile(
    r"(?:^|/)(?:\.env(?:\.(?!example|sample|template|dist)[\w.-]+)?|id_[a-z0-9]+"
    r"|[^/]*\.(?:pem|key|p12|pfx|jks|keystore))$",
    re.I,
)
GENERATED = re.compile(r"@generated|DO NOT EDIT|Code generated by|auto-?generated", re.I)
TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__|__mocks__|spec|specs|e2e|cypress|playwright)/"
    r"|(?:^|/)(?:test_[^/]+\.py|conftest\.py|[^/]+_test\.(?:py|go|rb|rs|dart)"
    r"|[^/]+\.(?:test|spec|e2e|cy)\.[cm]?[jt]sx?|[^/]+Tests?\.(?:java|kt|cs|swift))$",
    re.I,
)
E2E_PATH = re.compile(r"(?:^|/)(?:e2e|cypress|playwright|smoke)/|\.(?:e2e|cy)\.[cm]?[jt]sx?$", re.I)
ISSUE_MARKER = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")

_BLANK = re.compile(r"[^\n]")
TOKENS = {
    "c": re.compile(
        r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S
    ),
    # Rust: no single-quote strings, or a lifetime (`'a`) would swallow code.
    "rust": re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*\"""", re.S),
    "sql": re.compile(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'", re.S),
    "html": re.compile(r"<!--.*?-->", re.S),
}


# --- files -----------------------------------------------------------------------
class Src:
    """One readable text file of the target."""

    __slots__ = ("bare", "code", "kind", "lang", "rel", "sloc", "style", "test", "text")

    def __init__(self, rel: str, lang: str, style: str, kind: str, text: str) -> None:
        self.rel, self.lang, self.style, self.kind, self.text = rel, lang, style, kind, text
        self.test = bool(TEST_PATH.search(rel))
        self.code, self.bare = strip_comments(text, style)
        self.sloc = sum(1 for line in self.code.splitlines() if line.strip())


def strip_comments(text: str, style: str) -> tuple[str, str]:
    """Return (code, bare): comments blanked; `bare` also blanks string contents.

    Line numbers survive, so a match position still maps to the right line.
    """
    if style in TOKENS:

        def is_comment(s: str) -> bool:
            return s[:2] in ("//", "/*", "--", "<!")

        def drop(m: re.Match) -> str:
            s = m.group(0)
            return _BLANK.sub(" ", s) if is_comment(s) else s

        def drop_all(m: re.Match) -> str:
            s = m.group(0)
            return _BLANK.sub(" ", s) if is_comment(s) else s[0] + _BLANK.sub(" ", s[1:-1]) + s[-1]

        return TOKENS[style].sub(drop, text), TOKENS[style].sub(drop_all, text)
    if style in ("hash", "py"):
        lines = text.split("\n")
        skip: set[int] = set()
        if style == "py":
            try:
                for node in ast.walk(ast.parse(text)):
                    body = getattr(node, "body", None)
                    scoped = (
                        ast.Module,
                        ast.ClassDef,
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                    )
                    if isinstance(node, scoped) and body and isinstance(body[0], ast.Expr):
                        doc = body[0].value
                        if isinstance(doc, ast.Constant) and isinstance(doc.value, str):
                            skip.update(range(body[0].lineno, (body[0].end_lineno or 0) + 1))
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                pass  # unparsable for this interpreter: keep the comment rule only
        out = [
            "" if (ln.lstrip().startswith("#") or i + 1 in skip) else ln
            for i, ln in enumerate(lines)
        ]
        code = "\n".join(out)
        return code, code
    return text, text


def git(root: Path, *args: str, timeout: int = 120) -> bytes | None:
    """stdout of a read-only git command run in `root`, or None when git cannot answer."""
    if not USE_GIT:
        return None
    try:
        done = subprocess.run(
            [*GIT, "-C", str(root), *args],
            capture_output=True,
            timeout=timeout,
            check=True,
            env=GIT_ENV,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def list_files(root: Path) -> tuple[list[str], str]:
    """Repo-relative paths: git's view when there is one (it honours .gitignore)."""
    out = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files = sorted(p for p in (out or b"").decode("utf-8", "replace").split("\0") if p)
    if files:
        return files, "git ls-files"
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS
            and (not d.startswith(".") or d in CI_DOT_DIRS)
            and not (here / d / "pyvenv.cfg").exists()
        )
        files.extend((here / f).relative_to(root).as_posix() for f in sorted(filenames))
        if len(files) > MAX_FILES:
            break
    return sorted(files), "walk"


def read_text(path: Path) -> str | None:
    """Text of a regular file under the size cap. Never follows a symlink, never blocks."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        if path.is_symlink():
            return None
        fd = os.open(path, flags)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        data = fh.read(MAX_BYTES + 1)
    return None if b"\0" in data[:8192] else data.decode("utf-8", "replace")


def load(root: Path, excludes: list[str]) -> tuple[list[Src], list[str], dict]:
    """Classified source files, every listed path, and what was left out and why."""
    paths, source = list_files(root)
    truncated = len(paths) > MAX_FILES
    paths = paths[:MAX_FILES]
    skipped: Counter = Counter()
    out: list[Src] = []
    for rel in paths:
        parts = rel.split("/")
        name = parts[-1]
        if any(p in EXCLUDED_DIRS for p in parts[:-1]):
            skipped["excluded_dir"] += 1
            continue
        if any(p.startswith(".") for p in parts[:-1]) or SECRET_FILE.search(rel):
            continue  # dot-directories are read only by the CI detector, by name
        if EXCLUDED_FILE.search(rel) or any(fnmatch.fnmatch(rel, g) for g in excludes):
            skipped["excluded_file"] += 1
            continue
        ext = os.path.splitext(name)[1].lower()
        spec, kind = (CODE.get(ext), "code") if ext in CODE else (MARKUP.get(ext), "markup")
        if spec is None:
            spec, kind = MARKUP_NAMES.get(name.split(".")[0]), "markup"
        if spec is None:
            continue
        path = root / rel
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_size > MAX_BYTES:
            skipped["over_1mb"] += 1
            continue
        text = read_text(path)
        if text is None:
            continue
        if GENERATED.search(text[:400]):
            skipped["generated"] += 1
            continue
        out.append(Src(rel, spec[0], spec[1], kind, text))
    return out, paths, {"file_source": source, "skipped": dict(skipped), "truncated": truncated}


# --- numbers ---------------------------------------------------------------------
def pct(values: list, p: float):
    """Nearest-rank percentile (no interpolation), or None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def ratio(a: float, b: float, digits: int = 4):
    return round(a / b, digits) if b else None


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def norm_linear(x: float, lo: float, hi: float) -> float:
    return max(0.0, min(100.0, 100.0 * (x - lo) / (hi - lo)))


def norm_log(x: float, lo: float, hi: float) -> float:
    span = math.log(hi) - math.log(lo)
    return max(0.0, min(100.0, 100.0 * (math.log(max(x, lo)) - math.log(lo)) / span))


# --- control flow ----------------------------------------------------------------
NOT_FUNCTIONS = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "with",
    "foreach",
    "using",
    "lock",
    "synchronized",
    "fixed",
    "return",
    "else",
    "do",
    "try",
    "finally",
    "throw",
    "typeof",
    "await",
    "yield",
    "in",
    "of",
    "case",
    "sizeof",
    "super",
}
REGION_BLOCK = re.compile(
    r"\b(?:class|interface|enum|struct|namespace|extends|implements|else|try|do|finally"
    r"|object|trait|module|case|default|return|new)\b|\s\?\s"
)
DECISION = {
    "default": re.compile(r"(?<![.\w$])(?:if|for|while|case|catch)\b|&&|\|\||\?\?|(?<=\s)\?(?=\s)"),
    "C#": re.compile(
        r"(?<![.\w$])(?:if|for|foreach|while|case|catch)\b|&&|\|\||\?\?|(?<=\s)\?(?=\s)"
    ),
    "PHP": re.compile(
        r"(?<![.\w$>])(?:if|elseif|for|foreach|while|case|catch)\b|&&|\|\||\?\?|(?<=\s)\?(?=\s)"
    ),
    "Swift": re.compile(
        r"(?<![.\w$])(?:if|guard|for|while|case|catch)\b|&&|\|\||\?\?|(?<=\s)\?(?=\s)"
    ),
}
ASSIGNED = re.compile(
    r"([A-Za-z_$][\w$]*)\s*(?::[^=;(){}]*)?[=:]\s*(?:async\s*)?(?:<[^<>()]*>\s*)?$"
)


def match_back(s: str, i: int, opener: str, closer: str, limit: int = 4000) -> int:
    """Index of the opener matching the closer at s[i], or -1."""
    depth = 0
    for j in range(i, max(-1, i - limit), -1):
        ch = s[j]
        if ch == closer:
            depth += 1
        elif ch == opener:
            depth -= 1
            if depth == 0:
                return j
    return -1


def ident_before(s: str, i: int) -> tuple[str, int]:
    """The identifier that ends just before index i (spaces skipped), and its start."""
    j = i
    while j > 0 and s[j - 1] in " \t\r\n":
        j -= 1
    k = j
    while k > 0 and (s[k - 1].isalnum() or s[k - 1] in "_$"):
        k -= 1
    return s[k:j], k


def arrow_name(s: str, end: int) -> str:
    """What an arrow function ending its head at `end` is assigned to, if anything.

    Handles `name = (a, b) =>`, `name: async (a) =>`, `name = x =>`, and a return type
    between the parameters and the arrow (`): Shape | null =>`).
    """
    k = end
    while k > 0 and s[k - 1] in " \t\r\n":
        k -= 1
    if k and s[k - 1] != ")":
        t, low = k, max(0, k - 200)
        while t > low and s[t - 1] not in ";{}=()":
            t -= 1
        if t > low and s[t - 1] == ")" and s[t:k].lstrip().startswith(":"):
            k = t
    if k and s[k - 1] == ")":
        k = match_back(s, k - 1, "(", ")")
        if k < 0:
            return "(anonymous)"
    else:
        k = ident_before(s, k)[1]
    named = ASSIGNED.search(s[max(0, k - 200) : k])
    return named.group(1) if named else "(anonymous)"


def c_header(s: str, brace: int, arrow: str | None) -> str | None:
    """Name of the function whose body opens at `brace`, or None if it is not one."""
    j = brace
    while j > 0 and s[j - 1] in " \t\r\n":
        j -= 1
    if j == 0:
        return None
    if arrow and s[max(0, j - len(arrow)) : j] == arrow:
        return arrow_name(s, j - len(arrow))
    k = j
    if s[j - 1] != ")":
        # `): Promise<void> {`, `) throws IOException {`, `) const {` — same line only.
        low = max(0, j - 160)
        while k > low:
            ch = s[k - 1]
            if (ch == ">" and k >= 2 and s[k - 2] not in "-=") or ch == "]":
                # a generic or tuple/index type: `Map<K, V>`, `[A, B]`, `T["id"]`
                opener = match_back(s, k - 1, "<" if ch == ">" else "[", ch, 200)
                if opener < 0:
                    break
                k = opener
            elif ch.isalnum() or ch in " \t_$.?:*-":
                k -= 1
            elif ch in "|&" and not (k >= 2 and s[k - 2] == ch) and s[k : k + 1] != ch:
                k -= 1  # a union or intersection type, never `||` or `&&`
            else:
                break
        if k == 0 or s[k - 1] != ")" or REGION_BLOCK.search(s[k:j]):
            return None
    opener = match_back(s, k - 1, "(", ")")
    if opener < 0:
        return None
    name, start = ident_before(s, opener)
    if not name:
        head = s[:opener].rstrip()
        if head.endswith(">"):
            generic = match_back(head, len(head) - 1, "<", ">", 300)
            if generic > 0:
                name, start = ident_before(head, generic)
    if not name or name in NOT_FUNCTIONS or ident_before(s, start)[0] == "new":
        return None
    return "(anonymous)" if name == "function" else name


def c_functions(src: Src) -> list[tuple[str, int, int]]:
    """(name, line, cyclomatic complexity) for each function found by scanning braces."""
    s = src.bare
    pairs: dict[int, int] = {}
    stack: list[int] = []
    for m in re.finditer(r"[{}]", s):
        if m.group(0) == "{":
            stack.append(m.start())
        elif stack:
            pairs[stack.pop()] = m.start()
    keyword = KEYWORD.get(src.lang)
    kw_re = re.compile(rf"\b({keyword})\b(?:\s*\([^()]*\))?\s*([A-Za-z_]\w*)?") if keyword else None
    arrow = ARROW.get(src.lang)
    found: list[tuple[int, int, str]] = []
    for opener in sorted(pairs):
        if kw_re:
            low = max(0, opener - 400)
            start = max(s.rfind(ch, low, opener) for ch in ";{}") + 1
            m = kw_re.search(s[max(start, low) : opener])
            name = (m.group(2) or m.group(1)) if m else None
        else:
            name = c_header(s, opener, arrow)
        if not name:
            continue
        close = pairs[opener]
        if src.lang == "TypeScript":
            # `method(): { ok: boolean } {` — the first block was the return type.
            body = close + 1
            while body < len(s) and s[body] in " \t\r\n":
                body += 1
            if body in pairs:
                opener, close = body, pairs[body]
        found.append((opener, close, name))
    found.sort()
    counts = [1] * len(found)
    open_fns: list[int] = []
    nxt = 0
    decision = DECISION.get(src.lang, DECISION["default"])
    for m in decision.finditer(s):
        pos = m.start()
        while nxt < len(found) and found[nxt][0] < pos:
            open_fns.append(nxt)
            nxt += 1
        while open_fns and found[open_fns[-1]][1] < pos:
            open_fns.pop()
        if open_fns:
            counts[open_fns[-1]] += 1  # innermost function only: nested bodies are their own
    return [(name, line_of(s, start), counts[i]) for i, (start, _end, name) in enumerate(found)]


def py_functions(text: str) -> list[tuple[str, int, int]] | None:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
    branch = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp)
    match_case = getattr(ast, "match_case", ())
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        cc, todo = 1, list(ast.iter_child_nodes(fn))
        while todo:
            node = todo.pop()
            if isinstance(node, nested):
                continue
            if isinstance(node, branch) or (match_case and isinstance(node, match_case)):
                cc += 1
            elif isinstance(node, ast.BoolOp):
                cc += len(node.values) - 1
            elif isinstance(node, ast.comprehension):
                cc += 1 + len(node.ifs)
            todo.extend(ast.iter_child_nodes(node))
        out.append((fn.name, fn.lineno, cc))
    return out


def control_flow(prod: list[Src], production_sloc: int) -> tuple[dict, list, list[str]]:
    functions: list[tuple[int, str, str, int]] = []  # (cc, file, name, line)
    covered = failed = 0
    regex_used = False
    for f in prod:
        if f.lang == "Python":
            fns = py_functions(f.text)
            if fns is None:
                failed += 1
                continue
        elif f.lang in C_STYLE or f.lang in KEYWORD:
            fns, regex_used = c_functions(f), True
        else:
            continue
        covered += f.sloc
        functions.extend((cc, f.rel, name, line) for name, line, cc in fns)
    ccs = [fn[0] for fn in functions]
    n = len(ccs)
    ui = sum(1 for cc, rel, _n, _l in functions if cc > 50 and rel.endswith((".tsx", ".jsx")))
    metrics = {
        "function_count": n,
        "avg_cyclomatic": round(sum(ccs) / n, 2) if n else None,
        "median_cyclomatic": pct(ccs, 0.5),
        "p90_cyclomatic": pct(ccs, 0.9),
        "p95_cyclomatic": pct(ccs, 0.95),
        "max_cyclomatic": max(ccs) if n else None,
        "functions_cc_gt_10": sum(1 for c in ccs if c > 10),
        "functions_cc_gt_20": sum(1 for c in ccs if c > 20),
        "functions_cc_gt_50": sum(1 for c in ccs if c > 50),
        "function_pct_cc_gt_10": ratio(sum(1 for c in ccs if c > 10), n),
        "ui_components_cc_gt_50": ui,
        "control_flow_coverage": ratio(covered, production_sloc, 2) or 0.0,
    }
    notes = []
    if regex_used:
        notes.append("regex_scanner")
    if failed:
        notes.append(f"parse_failures:{failed}")
    top = [
        {"function": name, "at": f"{rel}:{line}", "cc": cc}
        for cc, rel, name, line in sorted(functions, key=lambda t: (-t[0], t[1], t[3]))[:10]
    ]
    return metrics, top, notes


# --- import graph ----------------------------------------------------------------
JS_IMPORT_HEAD = re.compile(r"(?:^|[;\n])[ \t]*(import|export)\b")
JS_BARE = re.compile(r"""\s*['"]([^'"\n]+)['"]""")
JS_FROM = re.compile(r"""\s*(type\b)?[^'";]{0,1500}?\bfrom\s*['"]([^'"\n]+)['"]""")
JS_CALL = re.compile(r"""\b(?:require|import)\(\s*['"]([^'"\n]+)['"]\s*\)""")


def js_specs(code: str) -> set[str]:
    """Module specifiers a file needs at runtime. `import type` and `export type` are
    skipped: they are erased at compile time. Bounded windows keep this linear."""
    out = {m.group(1) for m in JS_CALL.finditer(code)}
    for head in JS_IMPORT_HEAD.finditer(code):
        rest = code[head.end() : head.end() + 1600]
        bare = JS_BARE.match(rest) if head.group(1) == "import" else None
        if bare:
            out.add(bare.group(1))
            continue
        m = JS_FROM.match(rest)
        if m and not m.group(1):
            out.add(m.group(2))
    return out


def js_aliases(root: Path, known: set[str]) -> list[tuple[str, str]]:
    """`@/*`-style prefixes from the root tsconfig/jsconfig, as (prefix, target dir)."""
    out = []
    for name in ("tsconfig.json", "jsconfig.json"):
        text = read_text(root / name)
        if not text:
            continue
        for alias, target in re.findall(r'"([^"*\n]*)\*"\s*:\s*\[\s*"([^"*\n]*)\*"', text):
            out.append((alias, target.removeprefix("./")))
    if any(p.startswith("src/") for p in known):
        out += [("@/", "src/"), ("~/", "src/")]
    return [*out, ("@/", ""), ("~/", "")]


def resolve_js(spec: str, importer: str, known: set[str], aliases: list) -> str | None:
    if spec.startswith("."):
        base = os.path.normpath(os.path.join(os.path.dirname(importer), spec)).replace("\\", "/")
        candidates = [base]
    else:
        candidates = [t + spec[len(a) :] for a, t in aliases if a and spec.startswith(a)]
    for base in candidates:
        stem = re.sub(r"\.(?:[cm]?js|jsx)$", "", base)  # ESM style: './x.js' names x.ts
        for cand in (base, *(b + e for b in (base, stem) for e in JS_EXTS)):
            if cand in known:
                return cand
        for ext in JS_EXTS:
            if f"{base}/index{ext}" in known:
                return f"{base}/index{ext}"
    return None


def resolve_py(dotted: str, importer: str, known: set[str]) -> str | None:
    """Look in the importer's folder, then each ancestor, then `src/` — never elsewhere."""
    rel = dotted.replace(".", "/")
    here = os.path.dirname(importer)
    bases = [here]
    while here:
        here = os.path.dirname(here)
        bases.append(here)
    for base in [*bases, "src"]:
        prefix = f"{base}/" if base else ""
        for cand in (f"{prefix}{rel}.py", f"{prefix}{rel}/__init__.py"):
            if cand in known:
                return cand
    return None


def py_edges(f: Src, known: set[str]) -> set[str]:
    try:
        tree = ast.parse(f.text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()
    out: set[str] = set()
    here = os.path.dirname(f.rel)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(resolve_py(alias.name, f.rel, known) or "")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = here
                for _ in range(node.level - 1):
                    base = os.path.dirname(base)
                stem = "/".join(p for p in (base, (node.module or "").replace(".", "/")) if p)
                for alias in node.names:
                    for cand in (f"{stem}/{alias.name}.py", f"{stem}.py", f"{stem}/__init__.py"):
                        if cand in known:
                            out.add(cand)
                            break
            elif node.module:
                for alias in node.names:
                    hit = resolve_py(f"{node.module}.{alias.name}", f.rel, known)
                    out.add(hit or resolve_py(node.module, f.rel, known) or "")
    out.discard("")
    out.discard(f.rel)
    return out


def tarjan(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """Strongly connected components, iteratively (deep graphs must not hit the stack)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(sorted(edges.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(edges.get(nxt, ())))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    top = stack.pop()
                    on_stack.discard(top)
                    comp.append(top)
                    if top == node:
                        break
                out.append(sorted(comp))
    return out


def architecture(root: Path, prod: list[Src], production_sloc: int) -> tuple[dict, dict]:
    mods = [f for f in prod if f.lang in GRAPH_LANGS]
    known = {f.rel for f in mods}
    aliases = js_aliases(root, known)
    edges: dict[str, set[str]] = {}
    for f in mods:
        if f.lang == "Python":
            edges[f.rel] = py_edges(f, known)
            continue
        hits = {resolve_js(spec, f.rel, known, aliases) for spec in js_specs(f.code)}
        edges[f.rel] = hits - {None, f.rel}
    n = len(mods)
    fan_out = [len(edges[f.rel]) for f in mods]
    fan_in: Counter = Counter(dst for dsts in edges.values() for dst in dsts)
    comps = tarjan(sorted(known), edges)
    cycles = sorted((c for c in comps if len(c) > 1), key=lambda c: (-len(c), c))
    edge_count = sum(fan_out)
    largest = len(cycles[0]) if cycles else 0
    metrics = {
        "module_count": n,
        "import_edge_count": edge_count,
        "import_edges_per_module": ratio(edge_count, n, 2),
        "p95_module_fanout": pct(fan_out, 0.95),
        "max_module_fanout": max(fan_out) if n else None,
        "p95_module_fanin": pct([fan_in.get(f.rel, 0) for f in mods], 0.95),
        "max_module_fanin": max(fan_in.values()) if fan_in else (0 if n else None),
        "circular_dependency_count": len(cycles),
        "cycles_per_module": ratio(len(cycles), n),
        "strongly_connected_component_count": len(comps),
        "largest_scc_size": largest,
        "largest_scc_pct": ratio(largest, n),
        "modules_in_cycles": sum(len(c) for c in cycles),
        "import_graph_coverage": ratio(sum(f.sloc for f in mods), production_sloc, 2) or 0.0,
    }
    hot = {
        "top_fan_out": [
            {"module": rel, "edges": len(dst)}
            for rel, dst in sorted(edges.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:10]
            if dst
        ],
        "top_fan_in": [
            {"module": rel, "edges": c}
            for rel, c in sorted(fan_in.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ],
        "cycles": [c[:12] for c in cycles[:10]],
    }
    return metrics, hot


# --- duplication -----------------------------------------------------------------
def duplication(prod: list[Src]) -> float | None:
    """Share of normalized code lines inside a 10-line window that occurs more than once."""
    seen: dict[int, tuple[int, int]] = {}
    dup: set[tuple[int, int]] = set()
    total = 0
    for fi, f in enumerate(prod):
        lines = [" ".join(ln.split()) for ln in f.code.splitlines()]
        lines = [ln for ln in lines if ln]
        total += len(lines)
        for i in range(len(lines) - DUP_WINDOW + 1):
            key = hash("\n".join(lines[i : i + DUP_WINDOW]))
            first = seen.setdefault(key, (fi, i))
            if first != (fi, i) and (first[0] != fi or i - first[1] >= DUP_WINDOW):
                dup.update((fi, j) for j in range(i, i + DUP_WINDOW))
                dup.update((first[0], j) for j in range(first[1], first[1] + DUP_WINDOW))
    return ratio(len(dup), total)


# --- scope counts ----------------------------------------------------------------
class Tally:
    """Distinct things counted for one scope metric, with where each was seen."""

    def __init__(self, rule: str, report_repeats: bool = False) -> None:
        self.rule = rule
        self.report_repeats = report_repeats  # a repeat is a defect only for some counts
        self.seen: dict[str, str] = {}
        self.repeats: list[str] = []

    def add(self, key: str, rel: str, line: int = 0) -> None:
        where = f"{rel}:{line}" if line else rel
        if key in self.seen:
            self.repeats.append(where)
        else:
            self.seen[key] = where

    def result(self) -> dict:
        out = {
            "value": len(self.seen),
            "source": "counted_from_artifacts",
            "rule": self.rule,
            "evidence": list(self.seen.values())[:EVIDENCE_CAP],
        }
        if self.repeats and self.report_repeats:
            out["duplicates"] = self.repeats[:EVIDENCE_CAP]
        return out


YAML_KEY = re.compile(r"^(\s*)(-\s+)?([\w./${}@*-]+|\"[^\"]+\"|'[^']+')\s*:(?:\s|$)")
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def yaml_children(text: str, path: list[str]) -> list[str]:
    """Mapping keys directly under a key path, by indentation (stdlib has no YAML)."""
    stack: list[tuple[int, str]] = []
    out: list[str] = []
    for raw in text.splitlines():
        m = YAML_KEY.match(raw)
        if not m or raw.lstrip().startswith("#"):
            continue
        indent = len(m.group(1)) + len(m.group(2) or "")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key = m.group(3).strip("\"'")
        if [k for _i, k in stack] == path and key not in out:
            out.append(key)
        stack.append((indent, key))
    return out


def yaml_leaf_keys(text: str) -> set[str]:
    stack: list[tuple[int, str]] = []
    out: set[str] = set()
    for raw in text.splitlines():
        m = YAML_KEY.match(raw)
        if not m or raw.lstrip().startswith("#"):
            continue
        indent = len(m.group(1)) + len(m.group(2) or "")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key = m.group(3).strip("\"'")
        if raw[m.end() :].strip() not in ("", "|", ">", "|-", ">-"):
            out.add(".".join([*(k for _i, k in stack), key]))
        stack.append((indent, key))
    return out


def json_leaf_keys(value, prefix: str = "") -> set[str]:
    if isinstance(value, dict):
        out: set[str] = set()
        for k, v in value.items():
            out |= json_leaf_keys(v, f"{prefix}.{k}" if prefix else str(k))
        return out
    if isinstance(value, list):
        out = set()
        for v in value:
            out |= json_leaf_keys(v, prefix)
        return out
    return {prefix} if prefix else set()


ROUTE_JS = re.compile(
    r"""(?<![\w$.])([A-Za-z_$][\w$]*)\s*\.\s*(get|post|put|patch|delete|options|head|all)"""
    r"""\(\s*(['"`])(/[^'"`\n]*)\3"""
)
ROUTE_RECEIVER = re.compile(r"^(?:app|server|route|routes|fastify|r|v\d+|\w*[Rr]outer|\w*App)$")
ROUTE_PY = re.compile(
    r"""^[ \t]*@[\w.]+\.(get|post|put|patch|delete|options|head|route|api_route|websocket)"""
    r"""\(\s*r?(['"])(/[^'"\n]*|)\2""",
    re.M,
)
ROUTE_DJANGO = re.compile(r"""\b(?:path|re_path|url)\(\s*r?['"]""")
ROUTE_JVM = re.compile(
    r"@(?:Get|Post|Put|Delete|Patch)Mapping\b|@RequestMapping\([^)]*\bmethod\s*="
    r"|^[ \t]*@(?:GET|POST|PUT|DELETE|PATCH)\b",
    re.M,
)
ROUTE_DOTNET = re.compile(
    r"""\[Http(?:Get|Post|Put|Delete|Patch)\b|\.Map(?:Get|Post|Put|Delete|Patch)\(\s*\""""
)
ROUTE_GO = re.compile(
    r"""\.(GET|POST|PUT|PATCH|DELETE|Get|Post|Put|Patch|Delete|HandleFunc|Handle)\(\s*"(/[^"]*)\""""
)
ROUTE_RAILS = re.compile(r"^[ \t]*(?:get|post|put|patch|delete|resources?|root)\b", re.M)
ROUTE_LARAVEL = re.compile(r"Route::(?:get|post|put|patch|delete|any|resource|apiResource)\(")
ROUTE_EXPORT = re.compile(
    r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b"
)
NEXT_ROUTE_FILE = re.compile(r"(?:^|/)app/(?:.*/)?route\.[cm]?[jt]sx?$|(?:^|/)\+server\.[jt]s$")
NEXT_API_FILE = re.compile(r"(?:^|/)pages/api/(?:.*/)?(?!_)[^/]+\.[cm]?[jt]sx?$")


EXAMPLE_DIR = re.compile(r"(?:^|/)(?:examples?|samples?|demos?|docs_src|docs?|tutorials?)/", re.I)


def count_routes(files: list[Src]) -> tuple[dict, dict]:
    t = Tally(
        "distinct (file, method, path) route registrations in production code; a repeat in "
        "one file counts once and is listed under duplicates; mount prefixes are not expanded",
        report_repeats=True,
    )
    per_file: Counter = Counter()

    def add(key: str, f: Src, pos: int) -> None:
        before = len(t.seen)
        t.add(f"{f.rel}|{key}", f.rel, line_of(f.code, pos))
        per_file[f.rel] += len(t.seen) - before

    for f in files:
        if f.kind != "code" or f.test:
            continue
        s = f.code
        if NEXT_ROUTE_FILE.search(f.rel):
            for m in ROUTE_EXPORT.finditer(s):
                add(m.group(1), f, m.start())
        elif NEXT_API_FILE.search(f.rel):
            add("handler", f, 0)
        elif f.lang in ("JavaScript", "TypeScript"):
            for m in ROUTE_JS.finditer(s):
                if ROUTE_RECEIVER.match(m.group(1)):
                    add(f"{m.group(2).upper()} {m.group(4)}", f, m.start())
        elif f.lang == "Python":
            for m in ROUTE_PY.finditer(s):
                add(f"{m.group(1).upper()} {m.group(3)}", f, m.start())
            if f.rel.endswith("urls.py"):
                for m in ROUTE_DJANGO.finditer(s):
                    add(f"path@{m.start()}", f, m.start())
        elif f.lang in ("Java", "Kotlin"):
            for m in ROUTE_JVM.finditer(s):
                add(f"map@{m.start()}", f, m.start())
        elif f.lang == "C#":
            for m in ROUTE_DOTNET.finditer(s):
                add(f"map@{m.start()}", f, m.start())
        elif f.lang == "Go":
            for m in ROUTE_GO.finditer(s):
                add(f"{m.group(1).upper()} {m.group(2)}", f, m.start())
        elif f.lang == "Ruby" and f.rel.endswith("routes.rb"):
            for m in ROUTE_RAILS.finditer(s):
                add(f"route@{m.start()}", f, m.start())
        elif f.lang == "PHP":
            for m in ROUTE_LARAVEL.finditer(s):
                add(f"route@{m.start()}", f, m.start())
    total = len(t.seen)
    top = max(per_file.values(), default=0)
    result = t.result()
    result["in_example_folders"] = sum(n for rel, n in per_file.items() if EXAMPLE_DIR.search(rel))
    return result, {"route_module_concentration": ratio(top, total, 2)}


def count_spec_operations(files: list[Src]) -> dict:
    t = Tally("path x method pairs in OpenAPI/Swagger files (the spec, not the code)")
    for f in files:
        if f.lang not in ("YAML", "JSON") or not re.search(
            r"^\s*[\"']?(?:openapi|swagger)[\"']?\s*:", f.text[:2000], re.M
        ):
            continue
        if f.lang == "JSON":
            try:
                paths = json.loads(f.text).get("paths", {})
            except (ValueError, AttributeError):
                continue
            for p, ops in (paths or {}).items():
                for method in ops if isinstance(ops, dict) else ():
                    if method.lower() in HTTP_METHODS:
                        t.add(f"{method.upper()} {p}", f.rel)
        else:
            for p in yaml_children(f.text, ["paths"]):
                for method in yaml_children(f.text, ["paths", p]):
                    if method.lower() in HTTP_METHODS:
                        t.add(f"{method.upper()} {p}", f.rel)
    return t.result()


PAGE_FILE = re.compile(
    r"(?:^|/)app/(?:.*/)?page\.(?:[jt]sx?|mdx)$|(?:^|/)\+page\.svelte$"
    r"|(?:^|/)app/routes/[^/]+\.[jt]sx?$"
)
PAGE_DIR = re.compile(r"(?:^|/)pages/(?!api/)(?:.*/)?(?!_)[^/]+\.(?:[jt]sx?|mdx|vue|svelte)$")
SCREEN_DIR = re.compile(r"(?:^|/)(?:screens|views)/[^/]+\.(?:[jt]sx?|vue|svelte|dart)$")
ROUTE_JSX = re.compile(r"""<Route\b[^>]*?\b(?:index\b|path\s*=\s*(?:\{\s*)?['"`]([^'"`]*))""")
ROUTER_HINT = re.compile(
    r"createBrowserRouter|createHashRouter|createMemoryRouter|useRoutes\(|RouterProvider"
    r"|createRouter\(|RouterModule|:\s*Routes\b|VueRouter|createWebHistory"
)
ROUTE_OBJ = re.compile(r"""\bpath\s*:\s*(['"`])([^'"`\n]*)\1""")


def count_pages(files: list[Src]) -> dict:
    file_based = Tally("")
    dir_based = Tally("")
    fallback = Tally("")
    router = Tally("")
    for f in files:
        if f.test or f.kind != "code":
            continue
        if PAGE_FILE.search(f.rel):
            file_based.add(f.rel, f.rel)
        elif PAGE_DIR.search(f.rel) and "/components/" not in f.rel:
            dir_based.add(f.rel, f.rel)
        elif SCREEN_DIR.search(f.rel):
            fallback.add(f.rel, f.rel)
        if f.lang in ("JavaScript", "TypeScript", "Vue"):
            for m in ROUTE_JSX.finditer(f.code):
                if m.group(1) not in ("*", "/*"):
                    router.add(
                        f"{f.rel}|{m.group(1)}|{m.start()}", f.rel, line_of(f.code, m.start())
                    )
            if ROUTER_HINT.search(f.code):
                for m in ROUTE_OBJ.finditer(f.code):
                    if m.group(2) not in ("*", "**", "/*"):
                        router.add(f"{f.rel}|{m.group(2)}", f.rel, line_of(f.code, m.start()))
    by_dir = dir_based if dir_based.seen else fallback
    best = by_dir if len(by_dir.seen) >= len(router.seen) else router
    return {
        "value": len(file_based.seen) + len(best.seen),
        "source": "counted_from_artifacts",
        "rule": "file-routed pages (app/**/page.*, +page.svelte, app/routes/*) plus the larger "
        "of: files in pages/ (else screens/ or views/), or router path entries "
        "(<Route path|index>, `path:` in router modules); wildcard routes excluded",
        "evidence": (list(file_based.seen.values()) + list(best.seen.values()))[:EVIDENCE_CAP],
    }


CLI_RE = re.compile(
    r"""\.add_parser\(\s*['"]|@(?:[\w.]+\.)?command\(|\.command\(\s*['"]|&cobra\.Command\{"""
)
JOB_RE = re.compile(
    r"@Scheduled\(|\bcron\.schedule\(|\bschedule\.scheduleJob\(|\bcrontab\(|@Cron\("
    r"|@(?:\w+\.)?(?:periodic_task|scheduled_job|on_schedule)\b|\.add_job\("
)
CONSUMER_RE = re.compile(
    r"""@(?:Kafka|Rabbit|Sqs|Jms|Stream)Listener\b|@(?:EventPattern|MessagePattern)\("""
    r"""|^[ \t]*@(?:\w+\.)?(?:shared_task|task)\b|\.consume\(|\bconsumer\.(?:run|subscribe)\("""
    r"""|\.subscribe\(\s*['"]""",
    re.M,
)


def count_pattern(files: list[Src], pattern: re.Pattern, rule: str, langs=None) -> Tally:
    t = Tally(rule)
    for f in files:
        if f.kind == "code" and not f.test and (langs is None or f.lang in langs):
            for m in pattern.finditer(f.code):
                t.add(f"{f.rel}@{m.start()}", f.rel, line_of(f.code, m.start()))
    return t


def count_cli(root: Path, files: list[Src]) -> dict:
    t = count_pattern(
        files,
        CLI_RE,
        "subcommand registrations (argparse add_parser, click/typer command, commander/yargs "
        "command, cobra.Command), package bin and console-script entries, plus code files "
        "directly in a top-level bin/ or scripts/ folder",
    )
    for f in files:
        if f.kind == "code" and not f.test and re.match(r"^(?:bin|scripts)/[^/]+$", f.rel):
            t.add(f"file:{f.rel}", f.rel)
    pkg = read_text(root / "package.json")
    if pkg:
        try:
            bins = json.loads(pkg).get("bin")
        except (ValueError, AttributeError):
            bins = None
        for name in bins if isinstance(bins, dict) else (["bin"] if isinstance(bins, str) else []):
            t.add(f"bin:{name}", "package.json")
    pyproject = read_text(root / "pyproject.toml") or ""
    for section in re.findall(
        r"^\[(?:project|tool\.poetry)\.scripts\]\n((?:(?!\[).*\n?)*)", pyproject, re.M
    ):
        for name in re.findall(r"^([\w.-]+)\s*=", section, re.M):
            t.add(f"script:{name}", "pyproject.toml")
    return t.result()


def count_jobs(files: list[Src], ci_texts: dict[str, str]) -> dict:
    t = count_pattern(
        files,
        JOB_RE,
        "scheduler registrations in code, `cron:` schedules in CI workflows, Kubernetes "
        "CronJob documents, and jobs declared in a deployment bundle (resources.jobs)",
    )
    for rel, text in ci_texts.items():
        for m in re.finditer(r"^\s*-\s*cron\s*:", text, re.M):
            t.add(f"{rel}@{m.start()}", rel, line_of(text, m.start()))
    for f in files:
        if f.lang != "YAML":
            continue
        for m in re.finditer(r"^kind:\s*CronJob\b|^\s*-\s*schedule\s*:", f.text, re.M):
            t.add(f"{f.rel}@{m.start()}", f.rel, line_of(f.text, m.start()))
        if re.search(r"^bundle\s*:", f.text, re.M) or "/resources/" in f"/{f.rel}":
            for job in yaml_children(f.text, ["resources", "jobs"]):
                t.add(f"job:{job}", f.rel)
    return t.result()


ENTITY_PATH = re.compile(
    r"(?:^|/)(?:types?|models?|entities|entity|domain|schemas?|dto|dtos|interfaces)/"
    r"|(?:^|/)(?:types|models|entities|schemas?)\.\w+$|\.(?:model|entity|types|dto|schema)\.\w+$",
    re.I,
)
ENTITY_TS = re.compile(
    r"^[ \t]*export\s+(?:default\s+)?(?:abstract\s+)?(?:interface|class)\s+([A-Za-z_]\w*)"
    r"|^[ \t]*export\s+type\s+([A-Za-z_]\w*)\s*(?:<[^=]*>)?\s*=\s*\{",
    re.M,
)
ENTITY_PY = re.compile(r"^class\s+([A-Za-z_]\w*)\s*(?:\(([^)]*)\))?\s*:", re.M)
ENTITY_PY_BASE = re.compile(r"\b(?:BaseModel|Model|Base|SQLModel|DeclarativeBase|Document)\b")
ENTITY_ANNOTATED = re.compile(r"@Entity\b[^{;]*?\bclass\s+([A-Za-z_]\w*)", re.S)
ENTITY_GO = re.compile(r"^type\s+([A-Za-z_]\w*)\s+struct\b", re.M)
PRISMA_MODEL = re.compile(r"^model\s+([A-Za-z_]\w*)\s*\{", re.M)


def count_entities(files: list[Src]) -> dict:
    t = Tally(
        "distinct names: exported interfaces, classes and object types in type/model/entity/"
        "schema/dto modules (names ending in Props excluded), ORM and @Entity classes, Python "
        "model classes, Go structs in model folders, Prisma models; enums are not entities"
    )
    for f in files:
        if f.test:
            continue
        in_place = bool(ENTITY_PATH.search(f.rel))
        s = f.code
        if f.lang == "Prisma":
            for m in PRISMA_MODEL.finditer(s):
                t.add(m.group(1), f.rel, line_of(s, m.start()))
        elif f.lang == "TypeScript" and in_place:
            for m in ENTITY_TS.finditer(s):
                name = m.group(1) or m.group(2)
                if not name.endswith("Props"):
                    t.add(name, f.rel, line_of(s, m.start()))
        elif f.lang == "Python":
            for m in ENTITY_PY.finditer(s):
                bases = m.group(2) or ""
                if "Enum" in bases or ENTITY_PY_BASE.fullmatch(m.group(1)):
                    continue  # an enum, or the declarative base itself
                if ENTITY_PY_BASE.search(bases) or in_place:
                    t.add(m.group(1), f.rel, line_of(s, m.start()))
        elif f.lang in ("Java", "Kotlin", "C#", "TypeScript"):
            for m in ENTITY_ANNOTATED.finditer(s):
                t.add(m.group(1), f.rel, line_of(s, m.start()))
        elif f.lang == "Go" and in_place:
            for m in ENTITY_GO.finditer(s):
                t.add(m.group(1), f.rel, line_of(s, m.start()))
    return t.result()


TABLE_PATTERNS = (
    re.compile(
        r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.\"`\[\]]+)",
        re.I,
    ),
    re.compile(r"""__tablename__\s*=\s*['"](\w+)['"]"""),
    re.compile(r"""@Entity\(\s*(?:\{\s*name\s*:\s*)?['"](\w+)['"]"""),
    re.compile(r"""\b(?:mongoose\.)?model\(\s*['"](\w+)['"]\s*,"""),
    re.compile(r"""\bsequelize\.define\(\s*['"](\w+)['"]"""),
    re.compile(r"""\b(?:pg|mysql|sqlite)Table\(\s*['"](\w+)['"]"""),
    re.compile(r"""\bcreateTable\(\s*['"](\w+)['"]"""),
    re.compile(r"""\bcreate_table\(?\s*[:'"](\w+)"""),
    re.compile(r"\bDbSet<\s*(\w+)\s*>"),
    re.compile(r"""\b(?:db\.collection|getCollection)\(\s*['"](\w+)['"]"""),
)
DJANGO_MODEL = re.compile(r"^class\s+(\w+)\s*\([^)]*\bmodels\.Model\b[^)]*\)\s*:", re.M)
CREATE_SCHEMA = re.compile(r"\bCREATE\s+SCHEMA\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w\"`]+)", re.I)


def count_tables(files: list[Src]) -> tuple[dict, int]:
    t = Tally(
        "distinct table or collection names (schema prefix dropped, case-insensitive) from "
        "CREATE TABLE statements, ORM table declarations, migrations and Prisma models"
    )
    schemas: set[str] = set()
    for f in files:
        if f.test:
            continue
        s = f.code
        if f.lang == "Prisma":
            for m in PRISMA_MODEL.finditer(s):
                t.add(m.group(1).lower(), f.rel, line_of(s, m.start()))
            continue
        for pattern in TABLE_PATTERNS:
            for m in pattern.finditer(s):
                parts = [p.strip('"`[]') for p in m.group(1).split(".")]
                if len(parts) > 1 and parts[-2]:
                    schemas.add(parts[-2].lower())
                if parts[-1]:
                    t.add(parts[-1].lower(), f.rel, line_of(s, m.start()))
        if f.lang == "Python":
            for m in DJANGO_MODEL.finditer(s):
                t.add(m.group(1).lower(), f.rel, line_of(s, m.start()))
        if f.lang == "SQL":
            schemas.update(m.group(1).strip('"`').lower() for m in CREATE_SCHEMA.finditer(s))
    return t.result(), len(schemas)


# package-name pattern -> label. A datastore driver is a datastore, not an integration.
DATASTORES = (
    (
        "postgres",
        r"^(?:pg|pg-promise|postgres|postgresql|psycopg[\w-]*|asyncpg|pgx|npgsql|@neondatabase/.*|github\.com/jackc/pgx.*|github\.com/lib/pq)$",
    ),
    ("mysql", r"^(?:mysql2?|pymysql|mysqlclient|mariadb|mysql-connector.*)$"),
    ("sqlite", r"^(?:sqlite3?|better-sqlite3|aiosqlite)$"),
    ("mssql", r"^(?:mssql|tedious|pyodbc|pymssql)$"),
    ("mongodb", r"^(?:mongodb|mongoose|pymongo|motor|mongoengine)$"),
    ("redis", r"^(?:redis|ioredis|aioredis|@upstash/redis|github\.com/redis/.*)$"),
    (
        "elasticsearch",
        r"^(?:@elastic/elasticsearch|elasticsearch\w*|@opensearch-project/.*|opensearch-py)$",
    ),
    ("dynamodb", r"^(?:@aws-sdk/(?:client|lib)-dynamodb|dynamoose|pynamodb)$"),
    (
        "object-storage",
        r"^(?:@aws-sdk/client-s3|minio|@google-cloud/storage|google-cloud-storage|@azure/storage-blob|azure-storage-blob)$",
    ),
    ("kafka", r"^(?:kafkajs|kafka-node|confluent-kafka|kafka-python|aiokafka|node-rdkafka)$"),
    ("rabbitmq", r"^(?:amqplib|amqp-connection-manager|pika|aio-pika)$"),
    ("sqs", r"^(?:@aws-sdk/client-sqs|sqs-consumer)$"),
    ("bigquery", r"^(?:@google-cloud/bigquery|google-cloud-bigquery)$"),
    ("snowflake", r"^(?:snowflake-sdk|snowflake-connector-python|snowflake-sqlalchemy)$"),
    ("databricks-sql", r"^(?:@databricks/sql|databricks-sql-connector|databricks-sql)$"),
    ("firestore", r"^(?:@google-cloud/firestore|google-cloud-firestore)$"),
    ("cassandra", r"^(?:cassandra-driver)$"),
    ("neo4j", r"^(?:neo4j|neo4j-driver)$"),
    ("clickhouse", r"^(?:@clickhouse/client|clickhouse-connect|clickhouse-driver)$"),
    ("duckdb", r"^(?:duckdb)$"),
    ("memcached", r"^(?:memcached|memjs|pymemcache)$"),
)
INTEGRATIONS = (
    ("aws", r"^(?:aws-sdk|boto3|botocore|aioboto3)$"),
    ("aws-{0}", r"^@aws-sdk/client-([\w-]+)$"),
    ("azure-{0}", r"^(?:@azure/|azure-)([\w-]+)$"),
    ("gcp-{0}", r"^(?:@google-cloud/|google-cloud-)([\w-]+)$"),
    ("firebase", r"^(?:firebase|firebase-admin|firebase_admin|@firebase/.*)$"),
    ("supabase", r"^(?:@supabase/.*|supabase)$"),
    ("stripe", r"^(?:stripe|@stripe/.*)$"),
    ("paypal", r"^(?:@paypal/.*|paypal.*)$"),
    ("twilio", r"^twilio$"),
    ("sendgrid", r"^(?:@sendgrid/.*|sendgrid)$"),
    ("mailgun", r"^(?:mailgun.*)$"),
    ("postmark", r"^(?:postmark.*)$"),
    ("resend", r"^resend$"),
    ("sentry", r"^(?:@sentry/.*|sentry-sdk|sentry_sdk)$"),
    ("datadog", r"^(?:dd-trace|ddtrace|datadog.*|@datadog/.*)$"),
    ("newrelic", r"^(?:newrelic)$"),
    ("auth0", r"^(?:auth0.*|@auth0/.*)$"),
    ("okta", r"^(?:@okta/.*|okta.*)$"),
    ("clerk", r"^(?:@clerk/.*)$"),
    ("msal", r"^(?:@azure/msal-.*|msal)$"),
    ("openai", r"^(?:openai|@azure/openai)$"),
    ("anthropic", r"^(?:@anthropic-ai/.*|anthropic)$"),
    ("cohere", r"^(?:cohere.*)$"),
    ("pinecone", r"^(?:@pinecone-database/.*|pinecone.*)$"),
    ("slack", r"^(?:@slack/.*|slack[-_]sdk|slack[-_]bolt)$"),
    ("github", r"^(?:@octokit/.*|octokit|pygithub)$"),
    ("jira", r"^(?:jira|jira-client|jira\.js|atlassian-python-api)$"),
    ("databricks", r"^(?:@databricks/(?!sql$).*|databricks-sdk|databricks-connect)$"),
    ("salesforce", r"^(?:jsforce|simple-salesforce)$"),
    ("hubspot", r"^(?:@hubspot/.*|hubspot.*)$"),
    ("zendesk", r"^(?:node-zendesk|zenpy|zendesk.*)$"),
    ("intercom", r"^(?:intercom.*|@intercom/.*)$"),
    ("segment", r"^(?:@segment/.*|analytics-node|segment-analytics-python)$"),
    ("mixpanel", r"^(?:mixpanel.*)$"),
    ("posthog", r"^(?:posthog.*)$"),
    ("amplitude", r"^(?:@amplitude/.*|amplitude.*)$"),
    ("launchdarkly", r"^(?:launchdarkly.*|@launchdarkly/.*)$"),
    ("algolia", r"^(?:algoliasearch.*)$"),
    ("cloudinary", r"^(?:cloudinary)$"),
    ("mapbox", r"^(?:mapbox.*|@mapbox/.*)$"),
    ("google-maps", r"^(?:@googlemaps/.*|googlemaps)$"),
    ("pusher", r"^(?:pusher.*)$"),
    ("plaid", r"^(?:plaid.*)$"),
    ("shopify", r"^(?:@shopify/.*|shopify.*)$"),
    ("contentful", r"^(?:contentful.*)$"),
    ("sanity", r"^(?:@sanity/client|sanity)$"),
    ("vercel-{0}", r"^@vercel/(blob|kv|postgres|edge-config)$"),
    ("bugsnag", r"^(?:@bugsnag/.*|bugsnag)$"),
    ("rollbar", r"^(?:rollbar)$"),
    ("logrocket", r"^(?:logrocket)$"),
)


def dependencies(root: Path, files: list[Src], paths: list[str]) -> dict[str, str]:
    """Runtime dependency name (lower-cased) -> manifest it was declared in."""
    deps: dict[str, str] = {}

    def add(names, rel: str) -> None:
        for n in names:
            if n and n.lower() not in ("python", "php"):
                deps.setdefault(n.lower(), rel)

    for f in files:
        name = f.rel.rsplit("/", 1)[-1]
        s = f.text
        if name == "package.json" or name == "composer.json":
            try:
                data = json.loads(s)
            except ValueError:
                continue
            section = data.get("dependencies" if name == "package.json" else "require")
            add(section if isinstance(section, dict) else (), f.rel)
        elif name == "pyproject.toml":
            for block in re.findall(r"^dependencies\s*=\s*\[(.*?)\]", s, re.M | re.S):
                add(
                    (
                        re.match(r"[\w.-]+", d).group(0)
                        for d in re.findall(r"""['"]([^'"]+)['"]""", block)
                        if re.match(r"[\w.-]+", d)
                    ),
                    f.rel,
                )
            for block in re.findall(
                r"^\[tool\.poetry\.dependencies\]\n((?:(?!\[).*\n?)*)", s, re.M
            ):
                add(re.findall(r"^([\w.-]+)\s*=", block, re.M), f.rel)
        elif name == "Cargo.toml":
            for block in re.findall(r"^\[dependencies\]\n((?:(?!\[).*\n?)*)", s, re.M):
                add(re.findall(r"^([\w.-]+)\s*=", block, re.M), f.rel)
        elif name == "Gemfile":
            add(re.findall(r"""^\s*gem\s+['"]([\w.-]+)['"]""", s, re.M), f.rel)
        elif name == "pom.xml":
            add(re.findall(r"<dependency>.*?<artifactId>([^<]+)</artifactId>", s, re.S), f.rel)
    for rel in paths:
        name = rel.rsplit("/", 1)[-1]
        if any(p in EXCLUDED_DIRS or p.startswith(".") for p in rel.split("/")[:-1]):
            continue
        if re.fullmatch(r"requirements[\w.-]*\.txt", name):
            text = read_text(root / rel) or ""
            add(re.findall(r"^\s*([A-Za-z0-9][\w.-]*)", text, re.M), rel)
        elif name == "go.mod":
            text = read_text(root / rel) or ""
            add(re.findall(r"^\s*([\w.-]+\.[\w.-]+/[\w./-]+)\s+v\d", text, re.M), rel)
        elif name.endswith((".csproj", ".gradle", ".gradle.kts")):
            text = read_text(root / rel) or ""
            add(re.findall(r'<PackageReference\s+Include="([^"]+)"', text), rel)
            add(re.findall(r"""(?:implementation|api)\s*\(?\s*['"]([^'":]+:[^'":]+)""", text), rel)
    return deps


def classify(deps: dict[str, str], table) -> dict[str, str]:
    """label -> evidence, for each dependency matching the table."""
    out: dict[str, str] = {}
    for dep, rel in sorted(deps.items()):
        for label, pattern in table:
            m = re.match(pattern, dep)
            if m:
                out.setdefault(label.format(*m.groups()) if m.groups() else label, f"{rel} ({dep})")
                break
    return out


ENV_TEMPLATE = re.compile(
    r"(?:^|/)(?:\.env\.(?:example|sample|template|dist)|[\w.-]*env\.(?:example|sample|template)|example\.env)$",
    re.I,
)
ENV_REF = re.compile(
    r"""process\.env\.([A-Z_][A-Z0-9_]*)|process\.env\[\s*['"]([A-Z_][A-Z0-9_]*)['"]"""
    r"""|import\.meta\.env\.([A-Z_][A-Z0-9_]*)|os\.environ(?:\.get)?[\[(]\s*['"]([A-Z_][A-Z0-9_]*)['"]"""
    r"""|os\.getenv\(\s*['"]([A-Z_][A-Z0-9_]*)['"]|System\.getenv\(\s*"([A-Z_][A-Z0-9_]*)\""""
    r"""|GetEnvironmentVariable\(\s*"([A-Z_][A-Z0-9_]*)"|os\.Getenv\(\s*"([A-Z_][A-Z0-9_]*)\""""
    r"""|ENV\[\s*['"]([A-Z_][A-Z0-9_]*)['"]"""
)
CONFIG_MANIFEST = re.compile(
    r"(?:^|/)(?:app|databricks|docker-compose[\w.-]*|compose|serverless|values[\w.-]*"
    r"|application[\w.-]*|appsettings[\w.-]*)\.(?:ya?ml|json|properties)$"
    r"|(?:^|/)(?:config|conf|deploy|deployment)/[^/]+\.(?:ya?ml|json|toml|properties|ini)$"
)
SECRET_NAME = re.compile(r"SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY|CREDENTIAL", re.I)


def count_config(root: Path, files: list[Src], paths: list[str]) -> tuple[dict, int]:
    t = Tally(
        "distinct names: keys in env template files, environment variables read in code, and "
        "dotted leaf keys of deploy/runtime manifests (app, bundle, compose, serverless, "
        "values, application, appsettings, and files in config/ conf/ deploy/); at most 200 "
        "per file; real env files are never opened"
    )
    for rel in paths:
        if ENV_TEMPLATE.search(rel):
            text = read_text(root / rel) or ""
            for m in re.finditer(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", text, re.M):
                t.add(m.group(1), rel, line_of(text, m.start()))
    for f in files:
        if f.kind == "code" and not f.test:
            for m in ENV_REF.finditer(f.code):
                t.add(next(g for g in m.groups() if g), f.rel, line_of(f.code, m.start()))
        elif CONFIG_MANIFEST.search(f.rel):
            if f.lang == "JSON":
                try:
                    keys = json_leaf_keys(json.loads(f.text))
                except ValueError:
                    keys = set()
            elif f.lang == "YAML":
                keys = yaml_leaf_keys(f.text)
            else:
                keys = set(re.findall(r"^\s*([\w.-]+)\s*[=:]", f.text, re.M))
            for key in sorted(keys)[:200]:
                t.add(key, f.rel)
    secrets = sum(1 for key in t.seen if SECRET_NAME.search(key.rsplit(".", 1)[-1]))
    return t.result(), secrets


ROLE_PATTERNS = (
    re.compile(r"""\bhas(?:Any)?(?:Role|Authority)\(\s*['"](\w+)['"]"""),
    re.compile(r"""\brole\s*(?:===?|!==?|==)\s*['"](\w+)['"]"""),
    re.compile(r"""\[Authorize\(\s*Roles\s*=\s*"([^"]+)\""""),
    re.compile(r"""\bpermission_level\s*:\s*['"]?(\w+)"""),
)
ROLE_LIST = re.compile(r"""@Roles\(([^)]*)\)|\b(?:allowed)?[Rr]oles\s*[:=]\s*\[([^\]]*)\]""")
ROLE_ENUM = re.compile(r"\benum\s+\w*(?:Role|Permission|Persona)\w*\s*\{([^}]*)\}")
ROLE_UNION = re.compile(r"\btype\s+\w*(?:Role|Permission|Persona)\w*\s*=([^;{]+);")
ROLE_PY_ENUM = re.compile(
    r"^class\s+\w*(?:Role|Permission|Persona)\w*\([^)]*Enum[^)]*\):\n((?:[ \t]+.*\n?)+)", re.M
)


def count_roles(files: list[Src]) -> dict:
    t = Tally(
        "distinct role or permission names (case-insensitive): members of Role/Permission/"
        "Persona enums and unions, literals in role lists and role checks, and deployment "
        "permission levels"
    )
    for f in files:
        if f.test:
            continue
        s = f.code
        for pattern in ROLE_PATTERNS:
            for m in pattern.finditer(s):
                for name in re.split(r"[,\s]+", m.group(1)):
                    if name:
                        t.add(name.lower(), f.rel, line_of(s, m.start()))
        for m in ROLE_LIST.finditer(s):
            for name in re.findall(r"""['"]([\w-]+)['"]""", m.group(1) or m.group(2) or ""):
                t.add(name.lower(), f.rel, line_of(s, m.start()))
        for m in ROLE_ENUM.finditer(s):
            for name in re.findall(r"^\s*([A-Za-z_]\w*)", m.group(1), re.M):
                t.add(name.lower(), f.rel, line_of(s, m.start()))
        for m in ROLE_UNION.finditer(s):
            for name in re.findall(r"""['"]([\w-]+)['"]""", m.group(1)):
                t.add(name.lower(), f.rel, line_of(s, m.start()))
        if f.lang == "Python":
            for m in ROLE_PY_ENUM.finditer(s):
                for name in re.findall(r"^[ \t]+([A-Za-z_]\w*)\s*=", m.group(1), re.M):
                    t.add(name.lower(), f.rel, line_of(s, m.start()))
    return t.result()


ENV_ALIASES = {
    "prod": "production",
    "prd": "production",
    "live": "production",
    "stg": "staging",
    "stage": "staging",
    "dev": "development",
    "develop": "development",
    "testing": "test",
}
ENV_WORDS = {
    "production",
    "staging",
    "development",
    "test",
    "qa",
    "uat",
    "preview",
    "sandbox",
    "demo",
    "preprod",
    "personal",
}
TARGET_FILE = re.compile(
    r"(?:^|/)\.env\.([\w-]+)$|(?:^|/)(?:application|appsettings|values|config|settings)[-.]([\w-]+)\.(?:ya?ml|json|properties)$"
    r"|(?:^|/)([\w-]+)\.tfvars$|(?:^|/)(?:environments|envs|overlays|stages)/([\w-]+)(?:/|\.\w+$)"
)


def count_targets(files: list[Src], paths: list[str], ci_texts: dict[str, str]) -> dict:
    t = Tally(
        "distinct environment names: targets declared in a deployment bundle, `environment:` "
        "in CI workflows, and environment-named files or folders (.env.<name>, "
        "application-<name>, values-<name>, <name>.tfvars, environments/<name>); aliases "
        "merged (prod=production, stg=staging, dev=development)"
    )

    def add(name: str, rel: str, declared: bool = False) -> None:
        name = ENV_ALIASES.get(name.lower(), name.lower())
        if declared or name in ENV_WORDS:
            t.add(name, rel)

    for f in files:
        if f.lang == "YAML" and re.search(r"^bundle\s*:", f.text, re.M):
            for target in yaml_children(f.text, ["targets"]):
                add(target, f.rel, declared=True)
    for rel, text in ci_texts.items():
        for m in re.finditer(
            r"^\s*environment\s*:\s*(?:\n\s+name\s*:\s*)?['\"]?([\w-]+)", text, re.M
        ):
            add(m.group(1), rel)
    for rel in paths:
        if any(p in EXCLUDED_DIRS for p in rel.split("/")):
            continue
        m = TARGET_FILE.search(rel)
        if m:
            add(next(g for g in m.groups() if g), rel)
    return t.result()


ENTRY_POINT = re.compile(
    r"\.listen\(|\buvicorn\.run\(|\bapp\.run\(|@SpringBootApplication\b|\bhttp\.ListenAndServe\("
    r"|\.Run\(\)|WebApplication\.CreateBuilder|\bcreateServer\(|\bserve\(\s*\{"
)


def count_components(files: list[Src], paths: list[str]) -> dict:
    found: dict[str, list[str]] = defaultdict(list)
    for rel in paths:
        name = rel.rsplit("/", 1)[-1]
        if any(p in EXCLUDED_DIRS for p in rel.split("/")):
            continue
        if re.fullmatch(r"Dockerfile(?:\.[\w.-]+)?|[\w.-]+\.Dockerfile", name):
            found["dockerfiles"].append(rel)
    for f in files:
        name = f.rel.rsplit("/", 1)[-1]
        if f.lang == "YAML":
            if re.match(r"(?:docker-)?compose[\w.-]*\.ya?ml$", name):
                services = yaml_children(f.text, ["services"])
                built = [s for s in services if "build" in yaml_children(f.text, ["services", s])]
                found["compose services with build"] += [f"{f.rel} ({s})" for s in built]
            for m in re.finditer(r"^kind:\s*(?:Deployment|StatefulSet|DaemonSet)\b", f.text, re.M):
                found["kubernetes workloads"].append(f"{f.rel}:{line_of(f.text, m.start())}")
            if re.match(r"serverless\.ya?ml$", name):
                found["serverless functions"] += [
                    f"{f.rel} ({fn})" for fn in yaml_children(f.text, ["functions"])
                ]
            if re.search(r"^bundle\s*:", f.text, re.M) or "/resources/" in f"/{f.rel}":
                found["bundle apps"] += [
                    f"{f.rel} ({a})" for a in yaml_children(f.text, ["resources", "apps"])
                ]
        elif name == "Procfile":
            found["Procfile processes"] += [
                f"{f.rel} ({p})" for p in re.findall(r"^(\w+)\s*:", f.text, re.M)
            ]
    kind, evidence = max(found.items(), key=lambda kv: len(kv[1]), default=("", []))
    if not evidence:
        # No descriptor: one process, but only when a server entry point is in the code.
        for f in files:
            hit = ENTRY_POINT.search(f.code) if f.kind == "code" and not f.test else None
            if hit:
                kind, evidence = "server entry point", [f"{f.rel}:{line_of(f.code, hit.start())}"]
                break
    return {
        "value": len(evidence),
        "source": "counted_from_artifacts",
        "rule": "separately runnable processes: the largest of Dockerfiles, compose services "
        "with a build, Kubernetes workloads, serverless functions, bundle apps, Procfile "
        "processes; with no deploy descriptor, one process if the code has a server entry "
        "point, otherwise none" + (f" (used: {kind})" if kind else " (none found)"),
        "evidence": evidence[:EVIDENCE_CAP],
        "inferred": kind == "server entry point",
    }


# --- environment, delivery, gates ------------------------------------------------
CI_SYSTEMS = (
    ("GitHub Actions", re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")),
    ("Jenkins", re.compile(r"(?:^|/)Jenkinsfile[\w.-]*$")),
    ("GitLab CI", re.compile(r"^\.gitlab-ci\.ya?ml$")),
    ("Azure Pipelines", re.compile(r"(?:^|/)azure-pipelines[\w.-]*\.ya?ml$")),
    ("CircleCI", re.compile(r"^\.circleci/config\.ya?ml$")),
    ("Bitbucket Pipelines", re.compile(r"^bitbucket-pipelines\.ya?ml$")),
    ("Buildkite", re.compile(r"^\.buildkite/[^/]+\.ya?ml$")),
    ("Travis CI", re.compile(r"^\.travis\.ya?ml$")),
    ("Drone", re.compile(r"^\.drone\.ya?ml$")),
    ("Cloud Build", re.compile(r"(?:^|/)cloudbuild[\w.-]*\.ya?ml$")),
    ("CodeBuild", re.compile(r"(?:^|/)buildspec[\w.-]*\.ya?ml$")),
)
TEST_CMD = re.compile(
    r"\b(?:pytest|tox|jest|vitest|mocha|rspec|phpunit|go test|cargo test|dotnet test|mvn\b[^\n]*\b(?:test|verify)|gradlew?\b[^\n]*\btest|(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?test|make\s+(?:test|check))\b"
)
LINT_CMD = re.compile(
    r"\b(?:eslint|ruff|flake8|pylint|golangci-lint|rubocop|biome|stylelint|ktlint|(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?lint|make\s+lint|prettier\s+--check|ruff\s+format\s+--check)\b"
)
TYPE_CMD = re.compile(r"\b(?:tsc|mypy|pyright|(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?type-?check)\b")
ENV_BRANCH = re.compile(
    r"""\b(?:NODE_ENV|APP_ENV|ENVIRONMENT|ENV|RAILS_ENV|FLASK_ENV|DJANGO_ENV)\b[^\n=]{0,24}[!=]==?\s*['"]\w+['"]"""
    r"""|[!=]==?\s*['"](?:production|prod|staging|development)['"]"""
)
HOST = re.compile(r"https?://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
HOST_NOISE = re.compile(
    r"(?:^|\.)(?:localhost|example\.(?:com|org|net)|w3\.org|schema\.org|json-schema\.org"
    r"|github\.com|githubusercontent\.com|npmjs\.com|mozilla\.org|apache\.org|opensource\.org"
    r"|creativecommons\.org|reactjs\.org|nextjs\.org|googleapis\.com|gstatic\.com|jsdelivr\.net"
    r"|unpkg\.com|cloudflare\.com|wikipedia\.org|stackoverflow\.com|python\.org|shields\.io)$"
)


def environment(
    root: Path, files: list[Src], paths: list[str]
) -> tuple[dict, dict[str, str], dict]:
    ci_texts: dict[str, str] = {}
    systems: dict[str, int] = {}
    for rel in paths:
        for name, pattern in CI_SYSTEMS:
            if pattern.search(rel):
                text = read_text(root / rel)
                if text is not None:
                    ci_texts[rel] = text
                    systems[name] = systems.get(name, 0) + 1
    ci_all = "\n".join(ci_texts.values())
    hosts: dict[str, str] = {}
    branches = 0
    for f in files:
        if f.kind != "code" or f.test:
            continue
        branches += len(ENV_BRANCH.findall(f.code))
        for m in HOST.finditer(f.code):
            host = m.group(1).lower()
            if not HOST_NOISE.search(host):
                hosts.setdefault(
                    ".".join(host.split(".")[-2:]), f"{f.rel}:{line_of(f.code, m.start())}"
                )
    metrics = {
        "ci_system_count": len(systems),
        "deploy_pipeline_lines": sum(1 for ln in ci_all.splitlines() if ln.strip()),
        "env_specific_code_paths": branches,
        "network_egress_endpoint_count": len(hosts),
        "automated_test_gate": bool(TEST_CMD.search(ci_all)),
        "lint_gate": bool(LINT_CMD.search(ci_all)),
        "typecheck_gate": bool(TYPE_CMD.search(ci_all)),
        "coverage_config_present": any(
            re.search(r"(?:^|/)(?:\.coveragerc|codecov\.ya?ml|\.nycrc[\w.]*|\.c8rc[\w.]*)$", p)
            for p in paths
        )
        or bool(re.search(r"--cov\b|--coverage\b|\bcoverage\s+run\b", ci_all)),
    }
    extras = {"ci_systems": sorted(systems), "egress_hosts": dict(sorted(hosts.items())[:20])}
    return metrics, ci_texts, extras


def is_production_path(rel: str) -> bool:
    parts = rel.split("/")
    return (
        os.path.splitext(rel)[1].lower() in CODE
        and not any(p in EXCLUDED_DIRS or p.startswith(".") for p in parts[:-1])
        and not EXCLUDED_FILE.search(rel)
        and not TEST_PATH.search(rel)
    )


def git_history(root: Path, since: str | None) -> tuple[dict, dict]:
    """Delivery signals from history. Identities are counted and discarded, never emitted."""
    empty = dict.fromkeys(
        (
            "commit_count",
            "merge_commit_count",
            "committer_identity_count",
            "fix_commit_share",
            "history_span_weeks",
            "active_weeks",
            "production_churn_lines",
        )
    )
    log = ["log", "--no-ext-diff", "--no-textconv", "--relative", "--numstat"]
    log += ["--format=%x01%ct%x02%ae%x02%P%x02%s"] + ([f"--since={since}"] if since else [])
    done = git(root, *log, "--", ".", timeout=180)
    if done is None:
        return empty, {}
    shallow = (git(root, "rev-parse", "--is-shallow-repository") or b"").strip()
    commits = []
    for block in done.decode("utf-8", "replace").split("\x01")[1:]:
        head, _, body = block.partition("\n")
        fields = head.split("\x02")
        if len(fields) < 4 or not fields[0].isdigit():
            continue
        churn = 0
        for row in body.splitlines():
            cols = row.split("\t")
            if len(cols) == 3 and cols[0].isdigit() and cols[1].isdigit():
                path = re.sub(r"\{[^{}]*? => ([^{}]*)\}", r"\1", cols[2]).split(" => ")[-1]
                if is_production_path(path.replace("//", "/")):
                    churn += int(cols[0]) + int(cols[1])
        commits.append((int(fields[0]), fields[1], len(fields[2].split()) > 1, fields[3], churn))
    if not commits:
        return empty, {}
    first = min(c[0] for c in commits)
    week0 = first - (first % 86400) - ((first // 86400 + 3) % 7) * 86400  # Monday 00:00 UTC
    per_week: Counter = Counter()
    churn_week: Counter = Counter()
    kinds: Counter = Counter()
    plain = [c for c in commits if not c[2]]
    for ts, _who, merge, subject, churn in commits:
        week = f"W{(ts - week0) // 604800 + 1}"
        per_week[week] += 1
        churn_week[week] += churn
        if not merge:
            m = re.match(r"(\w+)(?:\([^)]*\))?!?:", subject)
            kind = m.group(1).lower() if m else "other"
            kinds[
                kind
                if kind
                in (
                    "feat",
                    "fix",
                    "chore",
                    "docs",
                    "refactor",
                    "ci",
                    "test",
                    "perf",
                    "build",
                    "style",
                )
                else "other"
            ] += 1
    order = sorted(per_week, key=lambda w: int(w[1:]))
    metrics = {
        "commit_count": len(commits),
        "merge_commit_count": len(commits) - len(plain),
        "committer_identity_count": len({c[1].lower() for c in commits}),
        "fix_commit_share": ratio(kinds["fix"], len(plain), 2),
        "history_span_weeks": int(order[-1][1:]) if order else None,
        "active_weeks": len(order),
        "production_churn_lines": sum(c[4] for c in commits),
    }
    extras = {
        "commit_type_mix": dict(kinds.most_common()),
        "commits_per_week": {w: per_week[w] for w in order},
        "production_churn_per_week": {w: churn_week[w] for w in order},
        "shallow_history": shallow == b"true",
        "week_rule": "W1 is the calendar week (Monday, UTC) of the first commit in range",
    }
    return metrics, extras


# --- scoring ---------------------------------------------------------------------
def scope_units(m: dict) -> float:
    return round(sum(w * (m.get(k) or 0) for k, w in SCOPE_WEIGHTS.items()), 2)


NORM = {"linear": norm_linear, "log": norm_log}


def score(m: dict, stated: frozenset = frozenset()) -> dict:
    """Category scores and the ACI, from the contract's terms.

    A category is withheld (None) when one of its inputs is missing, or when it was
    measured for too little of the code and its inputs were not stated instead. The
    ACI is withheld unless all five categories are present: a renormalized leftover
    is not comparable with a full score.
    """
    got: dict[str, float] = {}
    withheld: dict[str, str] = {}
    for cat, terms in ACI["terms"].items():
        keys = [t[0] for t in terms]
        gate = ACI["coverage_gate"].get(cat)
        if any(m.get(k) is None for k in keys):
            withheld[cat] = "not measured: " + ", ".join(k for k in keys if m.get(k) is None)
        elif gate and (m.get(gate) or 0) < ACI["min_coverage"] and not set(keys) <= stated:
            withheld[cat] = f"{gate} is {m.get(gate) or 0} (minimum {ACI['min_coverage']})"
        else:
            got[cat] = sum(w * NORM[kind](m[k], lo, hi) for k, kind, lo, hi, w in terms)
    scores: dict = {cat: (round(got[cat], 1) if cat in got else None) for cat in ACI["weights"]}
    aci = None if withheld else round(sum(got[c] * w for c, w in ACI["weights"].items()), 1)
    scores.update(
        aci=aci,
        category=None if aci is None else next(n for lim, n in ACI["categories"] if aci < lim),
        withheld=withheld,
        scope_units=m.get("scope_units"),
    )
    return scores


def confidence(m: dict, meta: dict, notes: list[str], has_docs: bool, review: dict) -> dict:
    points = 100
    reasons = []

    def deduct(n: int, why: str) -> None:
        nonlocal points
        points -= n
        reasons.append(f"-{n}: {why}")

    if (m.get("control_flow_coverage") or 0) < ACI["min_coverage"]:
        deduct(10, "functions were analysed for under 80% of production code")
    if (m.get("import_graph_coverage") or 0) < ACI["min_coverage"]:
        deduct(10, "the import graph covers under 80% of production code (JS/TS and Python only)")
    if meta["file_source"] != "git ls-files":
        deduct(10, "no git index: generated and vendored files were separated by name rules only")
    if meta.get("truncated"):
        deduct(10, f"the file list was cut at {MAX_FILES:,} paths")
    if not has_docs:
        deduct(10, "scope was inferred without a README, docs folder or API spec")
    if not review["scope_reviewed"]:
        deduct(10, "scope counts are heuristics that no person has confirmed yet (--reviewed)")
    stated_scope = [k for k in review["stated"] if k in SCOPE_WEIGHTS]
    if stated_scope:
        deduct(5, f"{len(stated_scope)} scope count(s) were stated, not measured")
    if "regex_scanner" in notes:
        deduct(5, "cyclomatic complexity outside Python comes from a regex scanner, not a parser")
    if any(n.startswith(("parse_failures", "detector_failed")) for n in notes):
        deduct(
            5,
            "some files or detectors could not be analysed: "
            + ", ".join(n for n in notes if ":" in n),
        )
    points = max(points, 0)
    label = "High" if points >= 85 else "Medium" if points >= 65 else "Low"
    return {"score": points, "label": label, "reasons": reasons}


# --- the measurement -------------------------------------------------------------
def measure(root: Path, excludes: list[str], since: str | None) -> dict:
    files, paths, meta = load(root, excludes)
    code = [f for f in files if f.kind == "code"]
    prod = [f for f in code if not f.test]
    tests = [f for f in code if f.test]
    markup = [f for f in files if f.kind == "markup"]
    production_sloc = sum(f.sloc for f in prod)
    test_sloc = sum(f.sloc for f in tests)
    markup_sloc = sum(f.sloc for f in markup)
    by_lang: Counter = Counter()
    for f in prod:
        by_lang[f.lang] += f.sloc
    slocs = [f.sloc for f in prod]
    large = sum(1 for s in slocs if s > LARGE_FILE_SLOC)
    notes: list[str] = []
    m: dict = {
        "total_sloc": production_sloc + test_sloc + markup_sloc,
        "production_sloc": production_sloc,
        "test_sloc": test_sloc,
        "markup_config_sloc": markup_sloc,
        "source_file_count": len(prod),
        "test_file_count": len(tests),
        "language_count": sum(
            1 for v in by_lang.values() if production_sloc and v / production_sloc >= 0.01
        ),
        "average_file_sloc": round(production_sloc / len(prod), 2) if prod else None,
        "p95_file_sloc": pct(slocs, 0.95),
        "max_file_sloc": max(slocs) if slocs else None,
        "large_file_count": large,
        "large_file_pct": ratio(large, len(prod)),
        "markup_config_sloc_share": ratio(markup_sloc, production_sloc + test_sloc + markup_sloc),
        "generated_file_count": meta["skipped"].get("generated", 0),
        "skipped_large_file_count": meta["skipped"].get("over_1mb", 0),
    }
    cf, top_cc, cf_notes = control_flow(prod, production_sloc)
    m.update(cf)
    notes += cf_notes
    arch, hot = architecture(root, prod, production_sloc)
    m.update(arch)

    env_metrics, ci_texts, env_extras = environment(root, files, paths)
    deps = dependencies(root, files, paths)
    stores = classify(deps, DATASTORES)
    vendors = classify(
        {d: r for d, r in deps.items() if not classify({d: r}, DATASTORES)}, INTEGRATIONS
    )
    scope: dict[str, dict] = {}
    extra_metrics: dict = {}

    def guard(key: str, fn):
        try:
            return fn()
        except Exception as exc:
            notes.append(f"detector_failed:{key} ({type(exc).__name__})")
            return None

    routes = guard("api_route_count", lambda: count_routes(files))
    if routes:
        scope["api_route_count"], concentration = routes
        extra_metrics.update(concentration)
    tables = guard("db_table_or_collection_count", lambda: count_tables(files))
    if tables:
        scope["db_table_or_collection_count"], extra_metrics["schema_namespace_count"] = tables
    config = guard("config_key_count", lambda: count_config(root, files, paths))
    if config:
        scope["config_key_count"], extra_metrics["secret_reference_count"] = config
    detectors = {
        "public_api_operation_count": lambda: count_spec_operations(files),
        "ui_screen_or_page_count": lambda: count_pages(files),
        "cli_command_count": lambda: count_cli(root, files),
        "scheduled_job_count": lambda: count_jobs(files, ci_texts),
        "event_consumer_count": lambda: count_pattern(
            files,
            CONSUMER_RE,
            "queue, stream and topic consumers: listener annotations, task decorators, "
            "consume/subscribe calls with a named topic; webhooks count as routes",
        ).result(),
        "domain_entity_count": lambda: count_entities(files),
        "permission_or_role_count": lambda: count_roles(files),
        "platform_target_count": lambda: count_targets(files, paths, ci_texts),
        "deployment_component_count": lambda: count_components(files, paths),
    }
    for key, fn in detectors.items():
        result = guard(key, fn)
        if result:
            scope[key] = result
    scope["external_integration_count"] = {
        "value": len(vendors),
        "source": "counted_from_artifacts",
        "rule": "distinct third-party services recognised among runtime dependencies (cloud "
        "SDKs per service, SaaS, auth, observability); datastore drivers are counted as "
        "datastores instead; services called over raw HTTP are not seen - check egress_hosts",
        "evidence": [f"{k}: {v}" for k, v in vendors.items()][:EVIDENCE_CAP],
    }
    scope["datastore_count"] = {
        "value": len(stores),
        "source": "counted_from_artifacts",
        "rule": "distinct datastore kinds recognised among runtime dependencies (databases, "
        "caches, object stores, queues, search); several schemas in one database are one",
        "evidence": [f"{k}: {v}" for k, v in stores.items()][:EVIDENCE_CAP],
    }
    for key in SCOPE_WEIGHTS:
        scope.setdefault(
            key, {"value": 0, "source": "estimated", "rule": "detector failed", "evidence": []}
        )
        m[key] = scope[key]["value"]
    m["scope_units"] = scope_units(m)

    marker_count = sum(len(ISSUE_MARKER.findall(f.text)) for f in prod)
    test_ratio = ratio(test_sloc, production_sloc)
    m.update(
        duplication_pct=duplication(prod),
        test_to_prod_sloc_ratio=test_ratio,
        test_gap_ratio=None if test_ratio is None else round(1 - min(test_ratio, 0.5) / 0.5, 4),
        issue_marker_count=marker_count,
        issue_marker_density_per_ksloc=ratio(marker_count * 1000, production_sloc, 3),
        migration_count=sum(
            1
            for f in files
            if re.search(r"(?:^|/)(?:migrations?|migrate|versions)/", f.rel)
            and not f.rel.endswith(("__init__.py", "env.py", ".md", ".json", ".toml", ".ini"))
        ),
        runtime_dependency_count=len(deps),
        e2e_test_file_count=sum(1 for f in tests if E2E_PATH.search(f.rel)),
    )
    m.update(extra_metrics)
    m.update(env_metrics)
    git_metrics, git_extras = git_history(root, since)
    m.update(git_metrics)
    has_docs = any(
        re.search(r"^(?:README|docs/|doc/)|(?:openapi|swagger)[\w.-]*\.(?:json|ya?ml)$", p, re.I)
        for p in paths
    )
    for key in MEASURED_KEYS:
        m.setdefault(key, None)

    def functions_by(lang: str) -> str:
        if lang == "Python":
            return "ast"
        return "regex scanner" if lang in C_STYLE or lang in KEYWORD else "not analysed"

    commit = (git(root, "rev-parse", "--short", "HEAD") or b"").decode().strip() or None
    return {
        "schema_version": 1,
        "tool": {
            "name": "measure.py",
            "version": TOOL_VERSION,
            "contract_version": CONTRACT["contract_version"],
        },
        "snapshot": {"commit": commit, **meta, "since": since, "excludes": excludes},
        "metrics": m,
        "languages": {
            lang: {
                "sloc": sloc,
                "functions": functions_by(lang),
                "import_graph": lang in GRAPH_LANGS,
            }
            for lang, sloc in by_lang.most_common()
        },
        "scope": scope,
        "delivery": git_extras,
        "environment": env_extras,
        "hotspots": {
            "largest_files": [
                {"file": f.rel, "sloc": f.sloc}
                for f in sorted(prod, key=lambda f: (-f.sloc, f.rel))[:10]
            ],
            "highest_cc": top_cc,
            **hot,
        },
        "_notes": notes,
        "_has_docs": has_docs,
    }


def parse_sets(sets: list[str]) -> dict:
    """`KEY=VALUE` overrides as a dict; raises ValueError with a message a user can act on."""
    out = {}
    for item in sets:
        key, sep, raw = item.partition("=")
        if not sep or key not in MEASURED_KEYS:
            raise ValueError(
                f"--set takes KEY=VALUE with a metric the contract lists, got {item!r}"
            )
        low = raw.strip().lower()
        try:
            value = (
                {"true": True, "false": False, "null": None}[low]
                if low in ("true", "false", "null")
                else float(raw)
            )
        except ValueError:
            raise ValueError(
                f"--set {key} needs a number, true, false or null, got {raw!r}"
            ) from None
        out[key] = int(value) if isinstance(value, float) and value.is_integer() else value
    return out


def finish(profile: dict, sets: dict, rules: dict, reviewed: bool) -> dict:
    """Apply stated overrides, then (re)compute scope units, scores and confidence."""
    m = profile["metrics"]
    overrides = {}
    for key, value in sets.items():
        overrides[key] = {"measured": m[key], "stated": value, "rule": rules.get(key)}
        m[key] = value
        if key in profile["scope"]:
            profile["scope"][key].update(
                value=value, source="stated", measured=overrides[key]["measured"]
            )
            if rules.get(key):
                profile["scope"][key]["rule"] = rules[key]
    if "scope_units" not in overrides:
        m["scope_units"] = scope_units(m)
    profile["overrides"] = overrides
    profile["review"] = {"scope_reviewed": reviewed, "stated": sorted(overrides)}
    profile["scores"] = score(m, frozenset(overrides))
    profile["caveats"] = caveats(profile)
    profile["confidence"] = confidence(
        m, profile["snapshot"], profile.pop("_notes"), profile.pop("_has_docs"), profile["review"]
    )
    return profile


def caveats(p: dict) -> list[str]:
    """What a reader must know before using the numbers, worked out from this run."""
    m, scope = p["metrics"], p["scope"]
    out = []
    regex = [lang for lang, v in p["languages"].items() if v["functions"] == "regex scanner"]
    if regex:
        out.append(
            f"Cyclomatic complexity for {', '.join(regex)} comes from a regex scanner, not a parser: "
            "an approximation. Per-function values tend to run lower than a parser's and the average "
            "higher, because only functions with a braced body are counted. Compare only with this analyzer."
        )
    for cat, why in p["scores"]["withheld"].items():
        out.append(
            f"{cat} is withheld ({why}), so the ACI is withheld too. No partial total exists."
        )
    if m.get("api_route_count") and m.get("public_api_operation_count"):
        out.append(
            f"The API counts twice by definition: {m['api_route_count']} routes in code and "
            f"{m['public_api_operation_count']} operations in the spec. A project without a spec "
            "file scores lower on scope for the same API."
        )
    examples = scope.get("api_route_count", {}).get("in_example_folders")
    if examples:
        out.append(
            f"{examples} of {m['api_route_count']} routes sit under example or docs folders. "
            "Exclude those folders (--exclude) unless they are the product."
        )
    comp = scope.get("deployment_component_count", {})
    if comp.get("source") != "stated" and comp.get("inferred"):
        out.append(
            f"No deploy descriptor found; one runnable process was inferred from {comp['evidence'][0]}."
        )
    elif comp.get("source") != "stated" and not comp.get("value") and m.get("production_sloc"):
        out.append(
            "No deploy descriptor or server entry point found: deployment_component_count is 0. "
            "State it if this is a deployed service."
        )
    if p["delivery"].get("shallow_history"):
        out.append("Git history is shallow: the delivery metrics undercount.")
    if p["snapshot"]["file_source"] != "git ls-files":
        out.append("No git index was used: ignored build output may have been measured.")
    hosts = p["environment"]["egress_hosts"]
    if hosts:
        out.append(
            f"{len(hosts)} external hosts appear in code ({', '.join(list(hosts)[:6])}). An integration "
            "called over plain HTTP is not in external_integration_count."
        )
    for key, o in p["overrides"].items():
        out.append(
            f"{key} was stated as {o['stated']} (measured: {o['measured']}; rule: {o['rule'] or 'none given'})."
        )
    out.append(
        "Not visible to the analyzer: roles kept as data, environments defined outside the repo, "
        "integrations behind an internal gateway. Confirm them with someone who knows the system."
    )
    return out


def report(p: dict) -> str:
    m, s, c = p["metrics"], p["scores"], p["confidence"]

    def show(v) -> str:
        if v is None:
            return "n/a"
        return f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v)

    if s["aci"] is None:
        headline = "**ACI withheld** - " + "; ".join(f"{k}: {v}" for k, v in s["withheld"].items())
    else:
        headline = f"**ACI {s['aci']} ({s['category']})**"
    out = [
        f"# Complexity profile (measure.py {p['tool']['version']}, contract {p['tool']['contract_version']})",
        f"snapshot: commit {p['snapshot']['commit'] or 'n/a'}, files from {p['snapshot']['file_source']}, "
        f"skipped {p['snapshot']['skipped'] or 'nothing'}",
        "",
        f"{headline} | scope_units {show(m['scope_units'])} | confidence {c['score']} ({c['label']})",
        "",
        "| Category score (0-100) | Value | Weight |",
        "|---|---|---|",
    ]
    out += [f"| {k} | {show(s[k])} | {w} |" for k, w in ACI["weights"].items()]
    out += ["", "Confidence deductions:"] + [f"- {r}" for r in c["reasons"]]
    langs = "; ".join(
        f"{k} {v['sloc']:,} (functions: {v['functions']}, import graph: {'yes' if v['import_graph'] else 'no'})"
        for k, v in list(p["languages"].items())[:6]
    )
    out += [
        "",
        "## Size",
        f"production SLOC {show(m['production_sloc'])} in {show(m['source_file_count'])} files; "
        f"test SLOC {show(m['test_sloc'])} in {show(m['test_file_count'])} files; "
        f"markup/config SLOC {show(m['markup_config_sloc'])}; "
        f"files over {LARGE_FILE_SLOC} SLOC: {show(m['large_file_count'])}; languages counted: {show(m['language_count'])}",
        f"by language: {langs or 'none'}",
        "",
        "## Control flow",
        f"functions {show(m['function_count'])}; CC avg {show(m['avg_cyclomatic'])}, median {show(m['median_cyclomatic'])}, "
        f"p90 {show(m['p90_cyclomatic'])}, p95 {show(m['p95_cyclomatic'])}, max {show(m['max_cyclomatic'])}; "
        f"CC>10: {show(m['functions_cc_gt_10'])}, CC>20: {show(m['functions_cc_gt_20'])}, CC>50: {show(m['functions_cc_gt_50'])}; "
        f"coverage {show(m['control_flow_coverage'])}",
        "",
        "## Architecture",
        f"modules {show(m['module_count'])}, import edges {show(m['import_edge_count'])} "
        f"({show(m['import_edges_per_module'])} per module); fan-out p95/max {show(m['p95_module_fanout'])}/{show(m['max_module_fanout'])}; "
        f"fan-in p95/max {show(m['p95_module_fanin'])}/{show(m['max_module_fanin'])}; "
        f"cycles {show(m['circular_dependency_count'])}, largest SCC {show(m['largest_scc_size'])}; "
        f"coverage {show(m['import_graph_coverage'])}",
        "",
        "## Scope counts (review each against its evidence; restate with --set key=value --note key=rule)",
        "| Count | Value | x weight | Source | First evidence |",
        "|---|---|---|---|---|",
    ]
    for key, weight in SCOPE_WEIGHTS.items():
        item = p["scope"][key]
        first = item["evidence"][0] if item.get("evidence") else "-"
        dup = f" (+{len(item['duplicates'])} duplicate)" if item.get("duplicates") else ""
        out.append(
            f"| {key} | {show(item['value'])}{dup} | {weight} | {item['source']} | {first} |"
        )
    out += [
        "",
        "## Maintainability, gates, delivery",
        f"duplication {show(m['duplication_pct'])}; test gap ratio {show(m['test_gap_ratio'])}; "
        f"issue markers {show(m['issue_marker_count'])} ({show(m['issue_marker_density_per_ksloc'])}/KSLOC)",
        f"CI systems {show(m['ci_system_count'])} {p['environment']['ci_systems']}; test gate {m['automated_test_gate']}, "
        f"lint gate {m['lint_gate']}, type-check gate {m['typecheck_gate']}; route concentration {show(m['route_module_concentration'])}",
        f"commits {show(m['commit_count'])} ({show(m['merge_commit_count'])} merges) over {show(m['history_span_weeks'])} weeks, "
        f"{show(m['committer_identity_count'])} committer identities, fix share {show(m['fix_commit_share'])}, "
        f"production churn {show(m['production_churn_lines'])} lines",
        "",
        "## Hotspots",
    ]
    out += [f"- CC {h['cc']}: {h['function']} ({h['at']})" for h in p["hotspots"]["highest_cc"][:5]]
    out += [f"- {h['sloc']} SLOC: {h['file']}" for h in p["hotspots"]["largest_files"][:5]]
    out += [f"- cycle of {len(cyc)}: {' -> '.join(cyc[:4])}" for cyc in p["hotspots"]["cycles"][:3]]
    out += ["", "## Read before using these numbers"] + [f"- {line}" for line in p["caveats"]]
    return "\n".join(out)


# --- self-test -------------------------------------------------------------------
REFERENCE = {  # a measured reference project: these inputs must score to the values below
    "production_sloc": 30286,
    "source_file_count": 160,
    "language_count": 4,
    "function_count": 717,
    "p95_cyclomatic": 12,
    "avg_cyclomatic": 4.11,
    "function_pct_cc_gt_10": 0.0586,
    "max_cyclomatic": 145,
    "module_count": 160,
    "control_flow_coverage": 1.0,
    "import_graph_coverage": 1.0,
    "cycles_per_module": 0.0,
    "largest_scc_pct": 0.0,
    "p95_module_fanout": 9,
    "import_edges_per_module": 2.13,
    "duplication_pct": 0.0103,
    "large_file_pct": 0.10,
    "test_gap_ratio": 1.0,
    "issue_marker_density_per_ksloc": 0.066,
    "api_route_count": 73,
    "public_api_operation_count": 60,
    "ui_screen_or_page_count": 14,
    "cli_command_count": 10,
    "domain_entity_count": 44,
    "db_table_or_collection_count": 42,
    "external_integration_count": 3,
    "datastore_count": 1,
    "deployment_component_count": 1,
    "config_key_count": 147,
    "permission_or_role_count": 7,
    "platform_target_count": 6,
}
FIXTURE = {
    "api/server.js": (
        "const express = require('express');\nconst { load } = require('./store');\n"
        "const app = express();\n// app.get('/old', gone);\n"
        "app.get('/items', (req, res) => {\n  if (req.query.q && req.query.limit) {\n    return res.json(load(req.query.q));\n  }\n  res.json([]);\n});\n"
        "app.post('/items', save);\napp.get('/items', again);\n"
        "function save(req, res) {\n  for (const item of req.body) {\n    if (!item.id || !item.name) { return res.status(400).end(); }\n  }\n  res.status(201).end();\n}\n"
        "app.listen(process.env.PORT);\n"
    ),
    "api/store.js": "const { helper } = require('./util');\nexports.load = (q) => {\n  return helper(q);\n};\n",
    "api/util.js": "const store = require('./store');\nexports.helper = (q) => {\n  return q ? [q] : [];\n};\n",
    "jobs/sync.py": (
        '"""Sync job."""\nimport os\n\n\ndef run(rows):\n    """Run it."""\n    out = []\n'
        "    for row in rows:\n        if row and row.get('ok') or row is None:\n            out.append(row)\n"
        "    return [r for r in out if r]\n\n\nURL = os.environ['SYNC_URL']\n"
    ),
    "db/001.sql": "-- first\nCREATE TABLE app.items (id int);\nCREATE TABLE IF NOT EXISTS app.tags (id int);\n",
    "tests/server.test.js": "test('x', () => { expect(1).toBe(1); });\n",
    "package.json": '{"dependencies": {"express": "4", "pg": "8", "stripe": "12"}}\n',
}


def self_test() -> int:
    m = dict(REFERENCE)
    m["scope_units"] = scope_units(m)
    s = score(m)
    assert m["scope_units"] == 314.75, m["scope_units"]
    assert (s["code_size"], s["control_flow"], s["architecture"]) == (43.2, 43.1, 7.7), s
    assert (s["scope"], s["maintainability_risk"], s["aci"]) == (78.2, 36.2, 44.1), s
    assert s["category"] == "Moderate" and not s["withheld"], s
    low = score({**m, "control_flow_coverage": 0.4})
    assert low["aci"] is None and "control_flow" in low["withheld"], low
    assert score({**m, "control_flow_coverage": 0.4}, frozenset(m))["aci"] == 44.1
    assert pct([1, 2, 3, 4], 0.5) == 2 and pct(list(range(1, 101)), 0.95) == 95
    assert pct([], 0.5) is None
    specs = js_specs(
        "import a from './a';\nimport type { T } from './t';\nexport * from './b'\nrequire('./c')"
    )
    assert specs == {"./a", "./b", "./c"}, specs
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in FIXTURE.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        outside = root.parent / (root.name + "-outside.py")
        outside.write_text("def leaked():\n    return 1\n", encoding="utf-8")
        try:
            os.symlink(outside, root / "api" / "link.py")
            p = finish(
                measure(root, [], None),
                {"datastore_count": 2},
                {"datastore_count": "cache too"},
                True,
            )
        finally:
            outside.unlink()
    got = p["metrics"]
    cc = {h["function"]: h["cc"] for h in p["hotspots"]["highest_cc"]}
    assert set(got) == set(MEASURED_KEYS), set(got) ^ set(MEASURED_KEYS)
    assert "leaked" not in cc, "a symlink out of the tree was followed"
    assert got["api_route_count"] == 2 and p["scope"]["api_route_count"].get("duplicates")
    assert cc["save"] == 4 and cc["run"] == 7, cc  # 1+for+if+||; 1+for+if+and+or+for+if
    assert got["production_sloc"] == 36 and got["test_file_count"] == 1, got["production_sloc"]
    assert got["circular_dependency_count"] == 1 and got["largest_scc_size"] == 2, got
    assert got["db_table_or_collection_count"] == 2 and got["schema_namespace_count"] == 1
    assert got["external_integration_count"] == 1 and got["config_key_count"] == 2, p["scope"]
    assert got["datastore_count"] == 2 and p["overrides"]["datastore_count"]["measured"] == 1
    assert got["scope_units"] == 18.5 and p["confidence"]["score"] == 70, (
        got["scope_units"],
        p["confidence"],
    )
    assert p["scores"]["aci"] is not None and p["review"]["stated"] == ["datastore_count"]
    assert p["scope"]["deployment_component_count"]["inferred"], p["scope"][
        "deployment_component_count"
    ]
    assert any("datastore_count was stated as 2" in c for c in p["caveats"]), p["caveats"]
    print("self-test ok")
    return 0


def on_timeout(_signum, _frame) -> None:
    raise TimeoutError


def main() -> int:
    global USE_GIT
    ap = argparse.ArgumentParser(description="Measure a codebase's complexity metrics.")
    ap.add_argument("repo", nargs="?", help="folder to measure")
    ap.add_argument(
        "--out", default="estimation/metrics.json", help="JSON path inside the repo, or - to skip"
    )
    ap.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE", help="state a metric instead"
    )
    ap.add_argument(
        "--note", action="append", default=[], metavar="KEY=RULE", help="counting rule for a --set"
    )
    ap.add_argument(
        "--exclude", action="append", default=[], metavar="GLOB", help="extra paths to leave out"
    )
    ap.add_argument("--since", help="only count git history from this date (YYYY-MM-DD)")
    ap.add_argument("--reviewed", action="store_true", help="a person confirmed the scope counts")
    ap.add_argument("--no-git", action="store_true", help="never call git (untrusted checkout)")
    ap.add_argument("--timeout", type=int, default=600, help="wall-clock budget in seconds (POSIX)")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if not args.repo or not Path(args.repo).is_dir():
        print("error: give the folder to measure (measure.py <repo>)", file=sys.stderr)
        return 2
    try:
        sets = parse_sets(args.set)
        if any("=" not in x for x in args.note):
            raise ValueError("--note takes KEY=RULE")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    rules = dict(x.split("=", 1) for x in args.note)
    USE_GIT = not args.no_git
    root = Path(args.repo).resolve()
    target = (root / args.out).resolve() if args.out != "-" else None
    if target and root not in target.parents:
        print("error: --out must stay inside the measured folder", file=sys.stderr)
        return 2
    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, on_timeout)
        signal.alarm(max(args.timeout, 1))
    try:
        profile = finish(measure(root, args.exclude, args.since), sets, rules, args.reviewed)
    except TimeoutError:
        print(
            f"error: not finished after {args.timeout}s; narrow it with --exclude or raise --timeout",
            file=sys.stderr,
        )
        return 2
    if hasattr(signal, "SIGALRM"):
        signal.alarm(0)
    if target:
        target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(target, flags, 0o644), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(profile, indent=1) + "\n")
    print(report(profile))
    if target:
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
