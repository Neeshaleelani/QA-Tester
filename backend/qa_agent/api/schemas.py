"""Request and response shapes of the REST API."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from qa_agent.models.enums import Environment, RunStatus, TestType, Verdict
from qa_agent.models.request import GithubRepoStr, HttpUrlStr


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CreateRunBody(BaseModel):
    target_id: str
    scope: list[TestType] = Field(min_length=1)
    approval_required: bool = True
    token_budget: int | None = Field(default=None, gt=0)
    tool_call_budget: int | None = Field(default=None, gt=0)


class PlanDecisionBody(BaseModel):
    feedback: str | None = Field(default=None, max_length=2000)


class RunOut(_Out):
    id: str
    target_id: str
    requested_by: str
    status: RunStatus
    scope: list[str]
    approval_required: bool
    token_budget: int
    tokens_used: int
    tool_call_budget: int
    tool_calls_used: int
    verdict: Verdict | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class PlanOut(_Out):
    version: int
    status: str
    risk_summary: str
    content: dict[str, Any]
    decided_by: str | None
    feedback: str | None


class RunDetail(RunOut):
    plan: PlanOut | None = None


class TargetIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: HttpUrlStr
    environment: Environment  # "production" is rejected here, so it can never be stored
    auth_secret_ref: str | None = None
    notes: str | None = None
    repo_url: GithubRepoStr | None = None
    is_allowlisted: bool = False
    allow_destructive: bool = False


class TargetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    base_url: HttpUrlStr | None = None
    environment: Environment | None = None
    auth_secret_ref: str | None = None
    notes: str | None = None
    repo_url: GithubRepoStr | None = None
    is_allowlisted: bool | None = None
    allow_destructive: bool | None = None


class TargetOut(_Out):
    id: str
    name: str
    base_url: str
    environment: Environment
    is_allowlisted: bool
    allow_destructive: bool
    auth_secret_ref: str | None
    notes: str | None
    repo_url: str | None = None


class EvidenceOut(_Out):
    id: str
    kind: str
    summary: str
    sha256: str
    redacted: bool


class FindingOut(BaseModel):
    id: str
    run_id: str
    public_key: str
    severity: str
    priority: int
    confidence: str
    title: str
    finding: dict[str, Any]
    evidence: list[EvidenceOut]
