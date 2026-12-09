"""Report writer + reviewer outputs, and the final two-layer report."""

from enum import StrEnum

from pydantic import BaseModel, Field

from qa_agent.models.enums import TestStatus, TestType, Verdict
from qa_agent.models.finding import Finding


class Coverage(StrEnum):
    TESTED = "tested"
    PARTLY = "partly"
    NOT_TESTED = "not_tested"


class CoverageRow(BaseModel):
    area: str
    coverage: Coverage
    reason: str | None = None  # always present for gaps; the reviewer checks it


class NextStep(BaseModel):
    group: str  # "Fix now" | "Fix before release" | "Fix later"
    text: str
    effort: str  # "small" | "medium" | "large"


class Scoreboard(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    tests_planned: int = 0
    passed: int = 0
    failed: int = 0
    flaky: int = 0
    not_run: int = 0


class TestLogRow(BaseModel):
    __test__ = False

    test_id: str
    title: str
    test_type: TestType
    area: str
    status: TestStatus
    actual_result: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    not_tested_reason: str | None = None


class ReviewIssue(BaseModel):
    kind: str  # "claim_without_evidence" | "unclear_wording" | "missing_coverage"
    detail: str


class Review(BaseModel):
    passed: bool
    issues: list[ReviewIssue] = Field(default_factory=list)


class ReportNarrative(BaseModel):
    """The only part of the report the Writer LLM composes. Everything factual
    (verdict, counts, coverage, findings) is assembled by code from saved results."""

    summary: str
    next_steps: list[NextStep] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    glossary: dict[str, str] = Field(default_factory=dict)


class Report(BaseModel):
    verdict: Verdict
    summary: str  # the plain-English first page
    scoreboard: Scoreboard = Field(default_factory=Scoreboard)
    notices: list[str] = Field(default_factory=list)  # e.g. "Run stopped at budget"
    next_steps: list[NextStep] = Field(default_factory=list)
    coverage: list[CoverageRow] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    working_well: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    glossary: dict[str, str] = Field(default_factory=dict)
    test_log: list[TestLogRow] = Field(default_factory=list)
    # Review issues still open after the last allowed rewrite (shown, never hidden).
    unresolved_issues: list[ReviewIssue] = Field(default_factory=list)
