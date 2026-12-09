"""What the Analyst LLM returns.

``FindingDraft`` deliberately has no ``public_key``, ``priority`` or trusted evidence:
code assigns the key and ranking, and derives the evidence from the tests that were
actually observed. The model only supplies the judgement and the wording.
"""

from pydantic import BaseModel, Field

from qa_agent.models.enums import Confidence, Severity
from qa_agent.models.finding import DeveloperNotes


class FindingDraft(BaseModel):
    title: str  # plain words describing the EFFECT, not the mechanism
    plain_explanation: str
    business_impact: str
    severity: Severity
    confidence: Confidence
    area: str
    reproduction_steps: list[str] = Field(min_length=1)
    expected_result: str
    actual_result: str
    test_ids: list[str] = Field(min_length=1)  # the failing tests that show this problem
    developer_notes: DeveloperNotes


class AnalystOutput(BaseModel):
    findings: list[FindingDraft] = Field(default_factory=list)
