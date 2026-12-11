"""The repository tool. Only ever called through ``SafetyWrapper``.

It makes a shallow, read-only copy of a public GitHub repository, scans the files with
plain code (analysis/code_rules.py) and deletes the copy. Nothing in the repository is
ever executed or imported: git hooks are not copied by a clone, and the copy is only read.
"""

import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from qa_agent.analysis.code_rules import scan_directory
from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.safety import ToolRaw, ToolRequest
from qa_agent.tools.safety.errors import SafetyViolation
from qa_agent.tools.safety.wrapper import ToolFn

CLONE_TIMEOUT_S = 90
MAX_REPO_MB = 150

CloneFn = Callable[[str, Path], None]


class RepoRefused(SafetyViolation):
    code = "repo_refused"


def git_clone(url: str, dest: Path) -> None:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    cmd = [
        "git", "-c", "core.symlinks=false", "-c", "protocol.file.allow=never",
        "clone", "--depth", "1", "--single-branch", "--no-tags", url, str(dest),
    ]  # fmt: skip
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, url validated upstream
            cmd, env=env, capture_output=True, text=True, timeout=CLONE_TIMEOUT_S
        )
    except FileNotFoundError as exc:
        raise RepoRefused("git is not installed on the server") from exc
    except subprocess.TimeoutExpired as exc:
        raise RepoRefused(
            f"cloning took longer than {CLONE_TIMEOUT_S}s, so it was stopped"
        ) from exc
    if done.returncode != 0:
        # A missing or private repo is not retryable; never echo anything but the first line.
        raise RepoRefused(
            "could not clone the repository (it must be public): "
            + (done.stderr.strip().splitlines() or ["unknown error"])[-1][:160]
        )


def _dir_mb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1_000_000


def _rm_readonly(func, path, _exc) -> None:  # git marks pack files read-only on Windows
    os.chmod(path, stat.S_IWRITE)
    func(path)


def make_repo_scanner(*, clone: CloneFn = git_clone) -> ToolFn:
    def repo_scanner(request: ToolRequest, secret: str | None) -> ToolRaw:
        workdir = Path(tempfile.mkdtemp(prefix="qa-repo-"))
        try:
            dest = workdir / "repo"
            clone(request.url, dest)
            size = _dir_mb(dest)
            if size > MAX_REPO_MB:
                raise RepoRefused(
                    f"the repository is {size:.0f} MB, over the {MAX_REPO_MB} MB limit"
                )
            scan = scan_directory(dest, request.url)
        finally:
            shutil.rmtree(workdir, onerror=_rm_readonly)
        return ToolRaw(
            kind=EvidenceKind.CODE_EXCERPT,
            content=scan.model_dump_json(indent=2),
            summary=(
                f"code scan of {request.url}: {scan.files_scanned} files, "
                f"{len(scan.issues)} issue(s), {len(scan.routes)} route(s)"
            ),
            facts={"scan": scan.model_dump()},
        )

    return repo_scanner
