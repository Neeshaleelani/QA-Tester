import pytest
from pydantic import ValidationError

from qa_agent.models.enums import Confidence, Severity, TestStatus, TestType
from qa_agent.models.finding import DeveloperNotes, Finding
from qa_agent.models.plan import TestCase, TestPlan
from qa_agent.models.request import TestRequest
from qa_agent.models.results import TestResult


def make_finding(**over):
    base = dict(
        public_key="QA-001",
        title="Customers can be charged twice",
        plain_explanation="Clicking Pay twice charges the card twice.",
        business_impact="Refunds and lost trust.",
        severity=Severity.CRITICAL,
        priority=1,
        confidence=Confidence.VERIFIED,
        area="checkout",
        reproduction_steps=["Open cart", "Click Pay twice"],
        expected_result="One charge",
        actual_result="Two charges",
        evidence_ids=["ev-1"],
        developer_notes=DeveloperNotes(
            likely_cause="No idempotency key", suggested_fix="Add one", how_to_verify="Re-run"
        ),
    )
    base.update(over)
    return Finding(**base)


def test_production_environment_is_rejected():
    with pytest.raises(ValidationError):
        TestRequest(
            target_url="https://shop.example.com", environment="production", scope=[TestType.API]
        )


def test_staging_request_is_accepted():
    r = TestRequest(
        target_url="https://staging.example.com", environment="staging", scope=[TestType.API]
    )
    assert r.approval_required is True  # safe default


def test_verified_finding_without_evidence_is_rejected():
    with pytest.raises(ValidationError):
        make_finding(evidence_ids=[])


def test_suspected_finding_without_evidence_is_allowed():
    assert make_finding(evidence_ids=[], confidence=Confidence.SUSPECTED)


def test_not_tested_needs_reason():
    with pytest.raises(ValidationError):
        TestResult(test_id="TC-1", status=TestStatus.NOT_TESTED)


def test_passed_result_needs_evidence():
    with pytest.raises(ValidationError):
        TestResult(test_id="TC-1", status=TestStatus.PASSED)


def test_plan_needs_testers_for_its_cases():
    case = TestCase(
        id="TC-1",
        test_type=TestType.API,
        area="login",
        title="t",
        steps=["s"],
        expected_result="e",
        risk_level=Severity.HIGH,
    )
    with pytest.raises(ValidationError):
        TestPlan(risk_summary="x", test_cases=[case], selected_testers=[TestType.FUNCTIONAL])
