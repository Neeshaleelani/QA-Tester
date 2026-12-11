"""What the code scanner learned about a source repository. Plain data, safe in checkpoints."""

from pydantic import BaseModel, Field


class CodeIssue(BaseModel):
    check_id: str  # one of analysis.code_rules.CODE_CHECKS
    file: str  # path inside the repository
    line: int = 0
    detail: str  # short and already masked: a secret's value is never stored


class CodeRoute(BaseModel):
    method: str
    path: str
    file: str
    line: int
    guarded: bool  # a login-like check was seen (a heuristic, not a proof)


class CodeScan(BaseModel):
    repo_url: str
    files_scanned: int = 0
    python_files: int = 0
    frameworks: list[str] = Field(default_factory=list)
    issues: list[CodeIssue] = Field(default_factory=list)
    routes: list[CodeRoute] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # honest limits, e.g. "3 files skipped"
    evidence_id: str | None = None  # the stored scan record (set by the code_scan node)
