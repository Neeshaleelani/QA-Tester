"""Code scanning: the static rules, the repository tool, and the graph wiring (no network)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from qa_agent.analysis.code_rules import CODE_CHECKS, scan_directory
from qa_agent.models.enums import Confidence, TestStatus
from qa_agent.models.request import TestRequest
from qa_agent.tools.repo_scanner import RepoRefused, make_repo_scanner
from qa_agent.tools.safety import HostNotAllowed, ToolRequest
from tests.harness import build_harness

REPO = "https://github.com/acme/shop"
FAKE_KEY = "AKIAABCDEFGHIJKLMNOP"
FAKE_PASSWORD = "Zx93kLm20QpRw77"

BAD_APP = f'''
import hashlib, os, pickle, subprocess
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(debug=True)
app.add_middleware(CORSMiddleware, allow_origins=["*"])
DB_PASSWORD = "{FAKE_PASSWORD}"
AWS = "{FAKE_KEY}"

def get_current_user(): ...

@app.get("/items")
def items(): return []

@app.post("/items")
def add_item(db):
    db.execute(f"INSERT INTO items VALUES ({{db}})")
    return hashlib.md5(b"x").hexdigest()

@app.delete("/items/{{item_id}}")
def drop(item_id: int, user=Depends(get_current_user)):
    os.system("rm -rf " + str(item_id))
    subprocess.run("ls", shell=True)
    return pickle.loads(b"")

@app.post("/login")
def login(): ...
'''


def make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def issues(scan, check_id):
    return [i for i in scan.issues if i.check_id == check_id]


@pytest.fixture
def bad_repo(tmp_path):
    return make_repo(
        tmp_path,
        {
            "app/main.py": BAD_APP,
            ".env": "X=1",
            "requirements.txt": "fastapi\nrequests==2.31.0\n",
            "tests/test_a.py": f'PASSWORD = "{FAKE_PASSWORD}"\nx = eval(input())\n',
            "node_modules/pkg/index.js": f"const k = '{FAKE_KEY}'",
        },
    )


def test_every_planted_problem_is_found_with_file_and_line(bad_repo):
    scan = scan_directory(bad_repo, REPO)
    assert {i.file for i in issues(scan, "secrets")} >= {".env", "app/main.py"}
    assert len(issues(scan, "dangerous_calls")) == 3  # os.system, shell=True, pickle.loads
    assert len(issues(scan, "sql_injection")) == 1
    assert {i.detail for i in issues(scan, "insecure_settings")} >= {
        "debug=True",
        'CORS allows every origin ("*")',
    }
    assert len(issues(scan, "weak_crypto")) == 1
    assert all(i.line > 0 for i in issues(scan, "dangerous_calls"))
    assert scan.frameworks == ["fastapi"]


def test_secret_values_are_never_stored(bad_repo):
    dumped = scan_directory(bad_repo, REPO).model_dump_json()
    assert FAKE_KEY not in dumped and FAKE_PASSWORD not in dumped


def test_tests_and_vendored_folders_are_not_flagged(bad_repo):
    scan = scan_directory(bad_repo, REPO)
    files = {i.file for i in scan.issues}
    assert not any(f.startswith(("tests/", "node_modules/")) for f in files)


def test_unprotected_write_routes_are_listed_but_guarded_and_login_are_not(bad_repo):
    scan = scan_directory(bad_repo, REPO)
    flagged = [i.detail for i in issues(scan, "route_auth")]
    assert flagged == ["POST /items has no visible login or permission check"]
    assert {(r.method, r.path) for r in scan.routes} == {
        ("GET", "/items"), ("POST", "/items"), ("DELETE", "/items/{item_id}"), ("POST", "/login"),
    }  # fmt: skip


def test_a_guard_held_in_a_shared_constant_counts(tmp_path):
    make_repo(
        tmp_path,
        {
            "api.py": "from fastapi import APIRouter\nrouter = APIRouter()\n"
            "@router.post('/runs')\ndef make(body, _: auth.User = auth.AS_LEAD): ...\n"
            "@router.post('/open')\ndef open_(q: int = Query(5)): ...\n"
        },
    )
    flagged = [i.detail for i in issues(scan_directory(tmp_path, REPO), "route_auth")]
    assert flagged == ["POST /open has no visible login or permission check"]


def test_dependency_and_hygiene_checks(bad_repo):
    scan = scan_directory(bad_repo, REPO)
    assert [i.detail for i in issues(scan, "dependencies")] == ["fastapi is not pinned"]
    hygiene = " ".join(i.detail for i in issues(scan, "hygiene"))
    assert "no README" in hygiene and "no .gitignore" in hygiene


def test_a_clean_repo_has_no_issues(tmp_path):
    make_repo(
        tmp_path,
        {
            "app.py": "import os\nTOKEN = os.environ['TOKEN']\n",
            "tests/test_app.py": "def test_x(): pass\n",
            "README.md": "# hi",
            ".gitignore": ".env\n",
            "uv.lock": "",
            "pyproject.toml": "[project]\nname='x'\n",
        },
    )
    assert scan_directory(tmp_path, REPO).issues == []


def test_broken_python_does_not_stop_the_scan(tmp_path):
    make_repo(tmp_path, {"bad.py": "def (:", "ok.py": "eval(input())"})
    assert len(issues(scan_directory(tmp_path, REPO), "dangerous_calls")) == 1


def test_repo_url_must_be_a_github_repository():
    ok = TestRequest(
        target_url="https://a.test", environment="staging", scope=["code"], repo_url=f"{REPO}.git"
    )
    assert ok.repo_url.endswith(".git")
    for bad in (
        "https://evil.com/acme/shop",
        "http://github.com/a/b",
        "https://github.com/a",
        "file:///etc",
    ):
        with pytest.raises(ValidationError):
            TestRequest(
                target_url="https://a.test", environment="staging", scope=["code"], repo_url=bad
            )


# --- the tool ---------------------------------------------------------------------------------
def test_tool_scans_then_deletes_its_copy(bad_repo):
    seen = []

    def clone(url, dest):
        seen.append(dest)
        dest.mkdir(parents=True)
        for f in bad_repo.rglob("*"):
            if f.is_file():
                target = dest / f.relative_to(bad_repo)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(f.read_bytes())

    raw = make_repo_scanner(clone=clone)(ToolRequest(tool="repo_scanner", url=REPO), None)
    assert raw.facts["scan"]["issues"] and FAKE_KEY not in raw.content
    assert not seen[0].exists()  # the temporary copy is gone


def test_tool_refuses_a_failed_clone_and_still_cleans_up():
    def clone(url, dest):
        raise RepoRefused("could not clone")

    with pytest.raises(RepoRefused):
        make_repo_scanner(clone=clone)(ToolRequest(tool="repo_scanner", url=REPO), None)


# --- the graph --------------------------------------------------------------------------------
def copy_clone(source: Path):
    def clone(url, dest):
        dest.mkdir(parents=True)
        for f in source.rglob("*"):
            if f.is_file():
                target = dest / f.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(f.read_bytes())

    return clone


def test_code_only_run_uses_no_model_for_planning_and_reports_findings(bad_repo):
    h = build_harness(repo_tool=make_repo_scanner(clone=copy_clone(bad_repo)))
    _, _, result = h.start(scope=("code",), repo_url=REPO)

    assert not [c for c in h.llm.calls if c[0] == "planner"]  # no tokens spent planning
    by_id = {r.test_id: r for r in result["test_results"]}
    assert len(by_id) == len(CODE_CHECKS)
    assert by_id["CODE-01"].status == TestStatus.FAILED  # secrets
    assert by_id["CODE-01"].evidence_ids  # the stored scan
    assert by_id["CODE-08"].status == TestStatus.FAILED  # hygiene

    findings = {f.test_ids[0]: f for f in result["findings"]}
    assert findings["CODE-01"].confidence == Confidence.VERIFIED
    assert findings["CODE-06"].confidence == Confidence.SUSPECTED  # heuristic route check
    assert "false alarm" in findings["CODE-06"].plain_explanation
    assert result["report_draft"] is not None


def test_site_and_code_together_and_site_requests_never_reach_github(bad_repo):
    h = build_harness(repo_tool=make_repo_scanner(clone=copy_clone(bad_repo)))
    _, _, result = h.start(scope=("api", "code"), repo_url=REPO)
    ids = {r.test_id for r in result["test_results"]}
    assert "TC-001" in ids and "CODE-01" in ids
    assert all(r.url.host == "shop.test" for r in h.seen_requests)
    planner_input = json.loads(next(u for a, u in h.llm.calls if a == "planner"))
    assert planner_input["scope"] == ["api"]  # the model never plans code checks
    assert planner_input["code"]["frameworks"] == ["fastapi"]
    assert "/items" in planner_input["code"]["get_paths_without_parameters"]


def test_unreadable_repo_becomes_visible_gaps_not_a_crash():
    def clone(url, dest):
        raise RepoRefused("could not clone the repository (it must be public): not found")

    h = build_harness(repo_tool=make_repo_scanner(clone=clone))
    _, _, result = h.start(scope=("code",), repo_url=REPO)
    assert all(r.status == TestStatus.NOT_TESTED for r in result["test_results"])
    assert "must be public" in result["test_results"][0].not_tested_reason
    assert result["findings"] == []


def test_the_repo_host_is_only_open_to_the_repo_tool():
    h = build_harness()
    h.start(scope=("api",))
    ctx = h.ctx("run-1")
    ctx.repo_hosts = frozenset({"github.com"})
    with pytest.raises(HostNotAllowed):  # a normal tool cannot use the repo host
        h.deps.wrapper.call(
            ctx,
            "x",
            ToolRequest(tool="http_client", url="https://github.com/a/b"),
            h.deps.http_tool,
        )
    with pytest.raises(HostNotAllowed):  # the repo tool cannot reach other hosts
        h.deps.wrapper.call(
            ctx,
            "x",
            ToolRequest(tool="repo_scanner", url="https://evil.com/a/b"),
            lambda r, s: None,
        )


def test_old_databases_get_the_new_column(tmp_path):
    import sqlalchemy as sa

    from qa_agent.db.session import add_missing_columns

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE targets (id TEXT PRIMARY KEY, name TEXT)"))
    add_missing_columns(engine)
    add_missing_columns(engine)  # safe to repeat
    cols = {c["name"] for c in sa.inspect(engine).get_columns("targets")}
    assert "repo_url" in cols
