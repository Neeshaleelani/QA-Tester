"""What a tester returns, plus the 'gap' record for anything that failed."""

from pydantic import BaseModel, Field, model_validator

from qa_agent.models.enums import TestStatus


class TestResult(BaseModel):
    __test__ = False

    test_id: str
    status: TestStatus
    actual_result: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    duration_ms: int | None = None
    not_tested_reason: str | None = None

    @model_validator(mode="after")
    def rules(self):
        # Rule: never claim something was tested if it was not.
        if self.status == TestStatus.NOT_TESTED and not self.not_tested_reason:
            raise ValueError("not_tested requires a not_tested_reason")
        # Rule: testers must record evidence for each result they observed.
        observed = {TestStatus.PASSED, TestStatus.FAILED, TestStatus.FLAKY}
        if self.status in observed and not self.evidence_ids:
            raise ValueError(f"a {self.status} result needs at least one evidence id")
        return self


class AgentError(BaseModel):
    """A tool/node failure. It becomes a visible gap in the report, never hidden."""

    agent: str
    message: str
    affected_test_ids: list[str] = Field(default_factory=list)
