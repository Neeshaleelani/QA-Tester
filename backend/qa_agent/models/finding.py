"""What the Analyst returns. Written for two audiences: plain fields for managers,
developer_notes for developers (PRD: 'The QA report as a product')."""

from pydantic import BaseModel, Field, model_validator

from qa_agent.models.enums import Confidence, Severity


class DeveloperNotes(BaseModel):
    likely_cause: str
    suggested_fix: str
    how_to_verify: str


class Finding(BaseModel):
    public_key: str  # readable id such as "QA-007"
    title: str  # plain words describing the EFFECT
    plain_explanation: str  # what goes wrong and who it affects, no jargon
    business_impact: str
    severity: Severity
    priority: int = Field(ge=1)  # 1 is highest
    confidence: Confidence
    area: str
    reproduction_steps: list[str] = Field(min_length=1)
    expected_result: str
    actual_result: str
    evidence_ids: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    developer_notes: DeveloperNotes

    @model_validator(mode="after")
    def verified_needs_evidence(self):
        # Core trust rule (LLD prompt rules + schema): no evidence, no 'Verified'.
        if self.confidence == Confidence.VERIFIED and not self.evidence_ids:
            raise ValueError("a Verified finding needs at least one evidence id")
        return self
