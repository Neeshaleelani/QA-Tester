"""What the Planner agent must return."""

from pydantic import BaseModel, Field, model_validator

from qa_agent.models.enums import Severity, TestStatus, TestType


class TestCase(BaseModel):
    __test__ = False

    id: str  # e.g. "TC-001"
    test_type: TestType
    area: str  # e.g. "checkout", "login"
    title: str
    steps: list[str] = Field(min_length=1)
    expected_result: str
    risk_level: Severity  # business risk; the planner orders by this
    status: TestStatus = TestStatus.PLANNED


class TestPlan(BaseModel):
    __test__ = False

    risk_summary: str  # plain-language reasoning for the ranking
    test_cases: list[TestCase] = Field(min_length=1)
    selected_testers: list[TestType] = Field(min_length=1)

    @model_validator(mode="after")
    def testers_cover_cases(self):
        # Every case must be runnable by a tester the planner actually selected.
        missing = {c.test_type for c in self.test_cases} - set(self.selected_testers)
        if missing:
            raise ValueError(f"test cases need testers that were not selected: {sorted(missing)}")
        return self
