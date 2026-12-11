"""Static checks on a source tree. Plain code: no model, nothing is ever executed.

``scan_directory`` reads files (never imports or runs them) and returns a ``CodeScan``.
Python files are parsed with the standard ``ast`` module; every other text file is only
searched for secret patterns. A secret's value is masked before it is stored anywhere.

Honest limits: this is pattern-based analysis. It finds well-known bad habits with a file
and line number; it does not understand business logic and has no vulnerability database.
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from qa_agent.models.code import CodeIssue, CodeRoute, CodeScan
from qa_agent.models.enums import Severity

MAX_FILES = 3000
MAX_FILE_BYTES = 200_000
MAX_ISSUES_PER_CHECK = 25
SKIP_DIRS = {
    ".git", "node_modules", "venv", ".venv", "env", "__pycache__", "dist", "build",
    ".tox", ".mypy_cache", ".pytest_cache", "site-packages", ".idea", ".vscode",
}  # fmt: skip
TEXT_SUFFIXES = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg",
    ".txt", ".sh", ".env", ".conf", ".properties", ".html", ".xml", ".md",
}  # fmt: skip


@dataclass(frozen=True)
class CodeCheck:
    id: str
    title: str
    area: str
    risk: Severity
    expected: str
    heuristic: bool = False  # a pattern that may be wrong: its findings are never "Verified"


CODE_CHECKS: list[CodeCheck] = [
    CodeCheck("secrets", "No passwords or keys are stored in the code", "code: secrets",
              Severity.CRITICAL, "No secret values appear in the repository."),
    CodeCheck("dangerous_calls", "No dangerous calls (eval, shell commands, pickle)",
              "code: dangerous calls", Severity.HIGH,
              "The code never runs text as code or builds shell commands from input."),
    CodeCheck("sql_injection", "Database queries are built safely", "code: database",
              Severity.HIGH, "Queries use placeholders, not text glued together."),
    CodeCheck("insecure_settings", "Debug mode, open CORS and switched-off TLS checks are not used",
              "code: settings", Severity.MEDIUM, "Safe settings are used."),
    CodeCheck("weak_crypto", "Weak hashing (MD5 or SHA-1) is not used", "code: cryptography",
              Severity.MEDIUM, "Modern hashing is used for anything security related."),
    CodeCheck("route_auth", "Endpoints that change data check who is calling (heuristic)",
              "code: access control", Severity.HIGH,
              "Every endpoint that writes data has a login or permission check.",
              heuristic=True),
    CodeCheck("dependencies", "Dependencies are locked to exact versions", "code: dependencies",
              Severity.LOW, "A lock file or pinned versions make builds repeatable."),
    CodeCheck("hygiene", "The project has tests, a README and ignores its .env file",
              "code: hygiene", Severity.LOW, "Basic project hygiene is in place."),
]  # fmt: skip
CHECKS_BY_ID = {c.id: c for c in CODE_CHECKS}


def mask(value: str) -> str:
    return (value[:4] + "…" + f"({len(value)} chars)") if len(value) > 4 else "…"


# ---- secrets --------------------------------------------------------------------------
_STRONG_SECRETS = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("API key (sk-)", re.compile(r"\bsk-[A-Za-z0-9]{24,}\b")),
    ("Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
]
_GENERIC_SECRET = re.compile(
    r"""(?ix)\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)\b
        \s*[:=]\s*["']([^"'\s]{12,})["']"""
)
_PLACEHOLDER = re.compile(
    r"(?i)example|your|change|replace|dummy|sample|placeholder|xxx|\*\*\*|<|\$\{|todo|fake|test"
)


def _looks_like_secret(value: str) -> bool:
    return (
        not _PLACEHOLDER.search(value)
        and any(c.isdigit() for c in value)
        and any(c.isalpha() for c in value)
    )


def _is_test_path(rel: str) -> bool:
    parts = rel.lower().split("/")
    name = parts[-1]
    return (
        any(p in {"tests", "test", "__tests__", "fixtures", "examples", "docs"} for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.js", ".spec.js", ".md"))
    )


def scan_secrets(rel: str, text: str) -> list[CodeIssue]:
    issues: list[CodeIssue] = []
    name = rel.rsplit("/", 1)[-1].lower()
    if name == ".env" or (
        name.startswith(".env.") and not name.endswith((".example", ".sample", ".template"))
    ):
        issues.append(
            CodeIssue(check_id="secrets", file=rel, detail="an environment file is committed")
        )
    if name.endswith((".example", ".sample", ".template")):
        return issues
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, pattern in _STRONG_SECRETS:
            if m := pattern.search(line):
                issues.append(
                    CodeIssue(
                        check_id="secrets", file=rel, line=lineno,
                        detail=f"{label}: {mask(m.group(0))}",
                    )
                )  # fmt: skip
        m = None if _is_test_path(rel) else _GENERIC_SECRET.search(line)
        if m and _looks_like_secret(m.group(2)):
            detail = f"hard-coded {m.group(1).lower()}: {mask(m.group(2))}"
            issues.append(CodeIssue(check_id="secrets", file=rel, line=lineno, detail=detail))
    return issues


# ---- python AST checks -----------------------------------------------------------------
_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_GUARD_NAME = re.compile(r"(?i)login_required|auth|jwt|permission|requires|protected|token|role")
_GUARD_DEP = re.compile(
    r"(?i)auth|user|token|current|permission|role|admin|security|api_key|verify"
)
_PUBLIC_PATH = re.compile(
    r"(?i)login|logout|signin|signup|register|token|auth|webhook|health|callback|oauth"
)


def _unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001 - a odd node must never stop the scan
        return ""


def _dotted(node: ast.AST) -> str:
    return _unparse(node) if isinstance(node, ast.Attribute | ast.Name) else ""


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_const(node: ast.AST | None, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def _issue(check: str, rel: str, node: ast.AST, detail: str) -> CodeIssue:
    return CodeIssue(check_id=check, file=rel, line=getattr(node, "lineno", 0), detail=detail)


def _query_is_built(arg: ast.expr) -> bool:
    if isinstance(arg, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in arg.values)
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Mod | ast.Add):
        return isinstance(arg.left, ast.Constant) and isinstance(arg.left.value, str)
    return (
        isinstance(arg, ast.Call)
        and isinstance(arg.func, ast.Attribute)
        and arg.func.attr == "format"
        and isinstance(arg.func.value, ast.Constant)
    )


def _check_call(rel: str, node: ast.Call) -> list[CodeIssue]:
    out: list[CodeIssue] = []
    name = _dotted(node.func)
    first = node.args[0] if node.args else None

    if name in {"eval", "exec"} and not isinstance(first, ast.Constant):
        out.append(_issue("dangerous_calls", rel, node, f"{name}() runs text as code"))
    elif name in {"os.system", "os.popen"} and not isinstance(first, ast.Constant):
        out.append(_issue("dangerous_calls", rel, node, f"{name}() runs a shell command"))
    elif name.startswith("subprocess.") and _is_const(_kw(node, "shell"), True):
        out.append(_issue("dangerous_calls", rel, node, "subprocess with shell=True"))
    elif name in {"pickle.load", "pickle.loads", "marshal.loads", "cPickle.loads"}:
        out.append(_issue("dangerous_calls", rel, node, f"{name}() can run code from its input"))
    elif name == "yaml.load" and _kw(node, "Loader") is None and len(node.args) < 2:
        out.append(_issue("dangerous_calls", rel, node, "yaml.load() without a safe Loader"))

    is_execute = isinstance(node.func, ast.Attribute) and node.func.attr in {
        "execute",
        "executemany",
    }
    if is_execute and first is not None and _query_is_built(first):
        out.append(_issue("sql_injection", rel, node, "SQL text is built by joining strings"))

    if _is_const(_kw(node, "debug"), True):
        out.append(_issue("insecure_settings", rel, node, "debug=True"))
    if _is_const(_kw(node, "verify"), False):
        out.append(
            _issue("insecure_settings", rel, node, "TLS certificate check is off (verify=False)")
        )
    if name == "ssl._create_unverified_context":
        out.append(_issue("insecure_settings", rel, node, "TLS certificate check is off"))
    origins = _kw(node, "allow_origins")
    if isinstance(origins, ast.List | ast.Tuple) and any(
        _is_const(e, "*") or (isinstance(e, ast.Constant) and e.value == "*") for e in origins.elts
    ):
        out.append(_issue("insecure_settings", rel, node, 'CORS allows every origin ("*")'))

    if name in {"hashlib.md5", "hashlib.sha1"} and not _is_const(
        _kw(node, "usedforsecurity"), False
    ):
        out.append(_issue("weak_crypto", rel, node, f"{name}() is a weak hash"))
    return out


def _route_of(func: ast.FunctionDef | ast.AsyncFunctionDef, rel: str) -> list[CodeRoute]:
    guarded = False
    found: list[tuple[str, str]] = []
    for dec in func.decorator_list:
        text = _unparse(dec)
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
            attr, path = dec.func.attr, dec.args[0] if dec.args else None
            if isinstance(path, ast.Constant) and isinstance(path.value, str):
                if attr in _HTTP_METHODS:
                    found.append((attr.upper(), path.value))
                elif attr in {"route", "api_route"}:
                    methods = _kw(dec, "methods")
                    names = (
                        [e.value for e in methods.elts if isinstance(e, ast.Constant)]
                        if isinstance(methods, ast.List | ast.Tuple)
                        else ["GET"]
                    )
                    found += [(str(m).upper(), path.value) for m in names]
                if attr in _HTTP_METHODS | {"route", "api_route"}:
                    deps = _kw(dec, "dependencies")
                    guarded |= deps is not None and "Depends" in _unparse(deps)
                    continue
        if _GUARD_NAME.search(text):
            guarded = True
    for default in [*func.args.defaults, *func.args.kw_defaults]:
        # A guard is passed as a default: Depends(get_current_user), or a shared constant
        # such as auth.AS_LEAD that holds one. Plain literals (Query(), 5, "x") are not guards.
        if default is not None and not isinstance(default, ast.Constant):
            text = _unparse(default)
            is_plain_param = text.startswith(("Query(", "Body(", "Path(", "Header(", "Form("))
            if _GUARD_DEP.search(text) and not is_plain_param:
                guarded = True
    return [
        CodeRoute(method=m, path=p, file=rel, line=func.lineno, guarded=guarded) for m, p in found
    ]


def scan_python(
    rel: str, text: str, *, is_test: bool
) -> tuple[list[CodeIssue], list[CodeRoute], set[str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return [], [], set()
    issues: list[CodeIssue] = []
    routes: list[CodeRoute] = []
    frameworks: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            names = [mod or ""] if mod else [a.name for a in node.names]
            for n in names:
                root = n.split(".")[0]
                if root in {"fastapi", "flask", "django"}:
                    frameworks.add(root)
        if is_test:
            continue
        if isinstance(node, ast.Call):
            issues += _check_call(rel, node)
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "DEBUG" for t in node.targets
        ):
            if _is_const(node.value, True):
                issues.append(_issue("insecure_settings", rel, node, "DEBUG = True"))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            routes += _route_of(node, rel)
    return issues, routes, frameworks


# ---- project-level checks --------------------------------------------------------------
_LOCKFILES = {"uv.lock", "poetry.lock", "pipfile.lock", "pdm.lock", "pylock.toml"}
_PIN = re.compile(r"==|===|@|\bhttps?://")


def check_dependencies(rel_files: set[str], read) -> list[CodeIssue]:
    names = {f.rsplit("/", 1)[-1].lower() for f in rel_files}
    reqs = sorted(f for f in rel_files if re.fullmatch(r"(?i).*requirements[^/]*\.txt", f))
    has_pyproject = "pyproject.toml" in names
    if not reqs and not has_pyproject:
        return [
            CodeIssue(check_id="dependencies", file="", detail="no Python dependency file found")
        ]
    if names & _LOCKFILES:
        return []
    loose: list[CodeIssue] = []
    for f in reqs:
        for i, line in enumerate(read(f).splitlines(), start=1):
            line = line.split("#")[0].strip()
            if line and not line.startswith(("-", "git+")) and not _PIN.search(line):
                loose.append(
                    CodeIssue(
                        check_id="dependencies", file=f, line=i, detail=f"{line} is not pinned"
                    )
                )
    if not reqs:  # pyproject without a lock file
        loose.append(
            CodeIssue(
                check_id="dependencies",
                file="pyproject.toml",
                detail="no lock file (uv.lock, poetry.lock)",
            )
        )
    return loose


def check_hygiene(rel_files: set[str], read) -> list[CodeIssue]:
    issues = []
    lower = {f.lower() for f in rel_files}
    names = {f.rsplit("/", 1)[-1] for f in lower}
    if not any(
        f.rsplit("/", 1)[-1].startswith("test_") or "/tests/" in f or f.startswith("tests/")
        for f in lower
    ):
        issues.append(CodeIssue(check_id="hygiene", file="", detail="no automated tests found"))
    if not any(n.startswith("readme") for n in names):
        issues.append(CodeIssue(check_id="hygiene", file="", detail="no README"))
    gi = next((f for f in rel_files if f.rsplit("/", 1)[-1] == ".gitignore"), None)
    if gi is None:
        issues.append(CodeIssue(check_id="hygiene", file="", detail="no .gitignore"))
    elif ".env" not in read(gi):
        issues.append(
            CodeIssue(check_id="hygiene", file=gi, detail=".gitignore does not list .env")
        )
    return issues


def unguarded_write_routes(routes: list[CodeRoute]) -> list[CodeIssue]:
    return [
        CodeIssue(
            check_id="route_auth",
            file=r.file,
            line=r.line,
            detail=f"{r.method} {r.path} has no visible login or permission check",
        )  # fmt: skip
        for r in routes
        if r.method in _WRITE_METHODS and not r.guarded and not _PUBLIC_PATH.search(r.path)
    ]


# ---- the scan ----------------------------------------------------------------------------
def scan_directory(root: Path, repo_url: str = "") -> CodeScan:
    root = root.resolve()
    notes: list[str] = []
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(p in SKIP_DIRS for p in rel_parts[:-1]) or path.is_symlink() or not path.is_file():
            continue
        files.append(path)
    if len(files) > MAX_FILES:
        notes.append(f"only the first {MAX_FILES} of {len(files)} files were scanned")
        files = files[:MAX_FILES]

    rel_files = {p.relative_to(root).as_posix() for p in files}
    cache: dict[str, str] = {}

    def read(rel: str) -> str:
        if rel not in cache:
            try:
                path = root / rel
                cache[rel] = (
                    path.read_text(encoding="utf-8", errors="ignore")
                    if path.stat().st_size <= MAX_FILE_BYTES
                    else ""
                )
            except OSError:
                cache[rel] = ""
        return cache[rel]

    issues: list[CodeIssue] = []
    routes: list[CodeRoute] = []
    frameworks: set[str] = set()
    scanned = py_files = skipped_big = 0
    for path in files:
        rel = path.relative_to(root).as_posix()
        name = path.name.lower()
        if path.suffix.lower() not in TEXT_SUFFIXES and not name.startswith(".env"):
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            skipped_big += 1
            continue
        text = read(rel)
        scanned += 1
        issues += scan_secrets(rel, text)
        if path.suffix.lower() == ".py":
            py_files += 1
            found, found_routes, fw = scan_python(rel, text, is_test=_is_test_path(rel))
            issues += found
            routes += found_routes
            frameworks |= fw
    if skipped_big:
        notes.append(f"{skipped_big} file(s) over {MAX_FILE_BYTES // 1000} KB were skipped")
    if py_files == 0:
        notes.append("no Python files found: only secrets and project files were checked")

    issues += check_dependencies(rel_files, read)
    issues += check_hygiene(rel_files, read)
    issues += unguarded_write_routes(routes)

    capped: list[CodeIssue] = []
    seen: dict[str, int] = {}
    for issue in issues:
        seen[issue.check_id] = seen.get(issue.check_id, 0) + 1
        if seen[issue.check_id] <= MAX_ISSUES_PER_CHECK:
            capped.append(issue)
    for check_id, n in seen.items():
        if n > MAX_ISSUES_PER_CHECK:
            notes.append(f"{check_id}: showing {MAX_ISSUES_PER_CHECK} of {n} matches")
    return CodeScan(
        repo_url=repo_url,
        files_scanned=scanned,
        python_files=py_files,
        frameworks=sorted(frameworks),
        issues=capped,
        routes=routes[:200],
        notes=notes,
    )


def planner_hints(scan: CodeScan) -> dict:
    """A very small summary for the planner: a few hundred tokens at most."""
    get_paths = sorted(
        {r.path for r in scan.routes if r.method == "GET" and not re.search(r"[{<:]", r.path)}
    )[:20]
    return {
        "frameworks": scan.frameworks,
        "python_files": scan.python_files,
        "route_count": len(scan.routes),
        "get_paths_without_parameters": get_paths,
        "note": "route prefixes added elsewhere in the code are not visible here",
    }
