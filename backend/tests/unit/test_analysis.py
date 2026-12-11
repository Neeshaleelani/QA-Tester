"""Pure tests of the rules that make findings, verdicts and reviews trustworthy."""

import pytest

from qa_agent.analysis.findings import build_findings
from qa_agent.analysis.report_builder import (
    build_coverage,
    build_scoreboard,
    compute_verdict,
    fallback_narrative,
)
from qa_agent.analysis.review_rules import check_report
from qa_agent.graph.routing import route_after_review
from qa_agent.models.analysis import FindingDraft
from qa_agent.models.enums import Confidence, Severity, TestStatus, Verdict
from qa_agent.models.finding import DeveloperNotes
from qa_agent.models.plan import TestCase
from qa_agent.models.report import (
    Coverage,
    CoverageRow,
    NextStep,
    Report,
    Review,
    ReviewIssue,
)
from qa_agent.models.results import TestResult
from qa_agent.reports import theme


def make_case(id_, area="checkout", risk="high"):
    return TestCase(
        id=id_,
        test_type="api",
        area=area,
        title=f"Case {id_}",
        steps=["step"],
        expected_result="ok",
        risk_level=risk,
    )


def make_result(id_, status, evidence=("ev-1",), reason=None):
    observed = status in (TestStatus.PASSED, TestStatus.FAILED, TestStatus.FLAKY)
    return TestResult(
        test_id=id_,
        status=status,
        actual_result="got 500",
        evidence_ids=list(evidence) if observed else [],
        not_tested_reason=reason,
    )


def make_draft(test_ids, *, severity="high", confidence="verified", title="Pay breaks"):
    return FindingDraft(
        title=title,
        plain_explanation="p",
        business_impact="b",
        severity=severity,
        confidence=confidence,
        area="checkout",
        reproduction_steps=["s"],
        expected_result="e",
        actual_result="a",
        test_ids=test_ids,
        developer_notes=DeveloperNotes(likely_cause="c", suggested_fix="f", how_to_verify="v"),
    )


CASES = {c.id: c for c in (make_case("TC-1"), make_case("TC-2"), make_case("TC-3"))}


# --- findings: the trust rules ----------
def test_draft_pointing_at_a_passed_or_unknown_test_is_dropped():
    results = [make_result("TC-1", TestStatus.PASSED), make_result("TC-2", TestStatus.FAILED)]
    drafts = [make_draft(["TC-1"]), make_draft(["TC-999"], title="Invented")]
    findings = build_findings(drafts, results, CASES)
    # Neither draft was backed by a failing test; only the mechanical one for TC-2 remains.
    assert [f.test_ids for f in findings] == [["TC-2"]]


def test_evidence_comes_from_the_tests_not_from_the_model():
    results = [make_result("TC-1", TestStatus.FAILED, evidence=("ev-7", "ev-8"))]
    (finding,) = build_findings([make_draft(["TC-1"])], results, CASES)
    assert finding.evidence_ids == ["ev-7", "ev-8"]
    assert finding.confidence == Confidence.VERIFIED


def test_flaky_test_can_never_be_verified():
    results = [make_result("TC-1", TestStatus.FLAKY)]
    (finding,) = build_findings([make_draft(["TC-1"], confidence="verified")], results, CASES)
    assert finding.confidence == Confidence.SUSPECTED


def test_findings_sharing_a_test_are_merged_into_one():
    results = [make_result("TC-1", TestStatus.FAILED), make_result("TC-2", TestStatus.FAILED)]
    drafts = [
        make_draft(["TC-1"], title="Pay fails"),
        make_draft(["TC-1", "TC-2"], title="Payment is broken"),
    ]
    (finding,) = build_findings(drafts, results, CASES)
    assert finding.test_ids == ["TC-1", "TC-2"]


def test_same_title_is_a_duplicate_even_without_shared_tests():
    results = [make_result("TC-1", TestStatus.FAILED), make_result("TC-2", TestStatus.FAILED)]
    drafts = [make_draft(["TC-1"], title="Pay fails!"), make_draft(["TC-2"], title="pay  FAILS")]
    assert len(build_findings(drafts, results, CASES)) == 1


def test_every_failing_test_ends_up_in_a_finding():
    results = [make_result("TC-1", TestStatus.FAILED), make_result("TC-2", TestStatus.FAILED)]
    findings = build_findings([make_draft(["TC-1"], title="A")], results, CASES)
    assert {t for f in findings for t in f.test_ids} == {"TC-1", "TC-2"}


def test_keys_and_priority_are_assigned_by_rank_not_by_the_model():
    results = [make_result("TC-1", TestStatus.FAILED), make_result("TC-2", TestStatus.FAILED)]
    drafts = [
        make_draft(["TC-1"], severity="low", title="Minor"),
        make_draft(["TC-2"], severity="critical", title="Major"),
    ]
    findings = build_findings(drafts, results, CASES)
    assert [(f.public_key, f.priority, f.severity) for f in findings] == [
        ("QA-001", 1, Severity.CRITICAL),
        ("QA-002", 2, Severity.LOW),
    ]


# --- verdict ----------
def finding(severity, confidence="verified"):
    results = [make_result("TC-1", TestStatus.FAILED)]
    (f,) = build_findings(
        [make_draft(["TC-1"], severity=severity, confidence=confidence)], results, CASES
    )
    return f


@pytest.mark.parametrize(
    "findings, results, expected",
    [
        ([], [make_result("TC-1", TestStatus.PASSED)], Verdict.READY),
        ([finding("critical", "suspected")], [], Verdict.NOT_READY),
        ([finding("high", "verified")], [], Verdict.NOT_READY),
        ([finding("high", "suspected")], [], Verdict.READY_WITH_CONDITIONS),
        ([finding("low")], [], Verdict.READY_WITH_CONDITIONS),
        (
            [],
            [make_result("TC-1", TestStatus.NOT_TESTED, reason="x")],
            Verdict.READY_WITH_CONDITIONS,
        ),
    ],
)
def test_verdict_rules(findings, results, expected):
    assert compute_verdict(findings, results) == expected


# --- coverage ----------
def test_coverage_marks_gaps_with_their_reasons():
    cases = [
        make_case("TC-1", "login"),
        make_case("TC-2", "login"),
        make_case("TC-3", "search"),
        make_case("TC-4", "cart"),
    ]
    results = [
        make_result("TC-1", TestStatus.PASSED),
        make_result("TC-2", TestStatus.NOT_TESTED, reason="blocked by safety rules"),
        make_result("TC-3", TestStatus.NOT_TESTED, reason="browser not built"),
        make_result("TC-4", TestStatus.PASSED),
    ]
    rows = {r.area: r for r in build_coverage(cases, results)}
    assert rows["login"].coverage == Coverage.PARTLY and "blocked" in rows["login"].reason
    assert rows["search"].coverage == Coverage.NOT_TESTED
    assert rows["cart"].coverage == Coverage.TESTED and rows["cart"].reason is None


# --- reviewer rules ----------
def good_report(**over):
    base = dict(
        verdict=Verdict.NOT_READY,
        summary="Not ready. We found 1 problem. See the coverage table.",
        next_steps=[NextStep(group="Fix now", text="Fix QA-001", effort="small")],
        findings=[finding("high")],
    )
    base.update(over)
    return Report(**base)


def kinds(report):
    return [i.kind for i in check_report(report)]


def test_a_good_report_has_no_issues():
    assert check_report(good_report()) == []


def test_summary_must_state_the_verdict():
    assert "unclear_wording" in kinds(good_report(summary="We found 1 problem."))


def test_summary_must_not_contradict_the_verdict():
    report = good_report(
        verdict=Verdict.READY, summary="Ready. Although it is not ready for users."
    )
    assert any("not ready" in i.detail for i in check_report(report))


def test_ready_with_conditions_is_not_flagged_as_a_contradiction_of_ready():
    report = good_report(
        verdict=Verdict.READY_WITH_CONDITIONS, summary="Ready with conditions. Ok."
    )
    assert check_report(report) == []


def test_mentioning_a_finding_that_does_not_exist_is_flagged():
    report = good_report(summary="Not ready. QA-009 is the worst problem.")
    assert "claim_without_evidence" in kinds(report)


def test_unexplained_jargon_is_flagged_until_defined():
    summary = "Not ready. The payload is wrong."
    assert "unclear_wording" in kinds(good_report(summary=summary))
    assert kinds(good_report(summary=summary, glossary={"Payload": "The data sent"})) == []


def test_long_sentences_are_flagged():
    long = "Not ready. " + " ".join(["word"] * 30) + "."
    assert "unclear_wording" in kinds(good_report(summary=long))


def test_gap_without_reason_is_flagged():
    row = CoverageRow(area="login", coverage=Coverage.NOT_TESTED, reason=None)
    assert "missing_coverage" in kinds(good_report(coverage=[row]))


# --- review routing ----------
@pytest.mark.parametrize(
    "passed, round_, expected",
    [(True, 1, "finalise"), (False, 1, "writer"), (False, 2, "writer"), (False, 3, "finalise")],
)
def test_review_routing(passed, round_, expected):
    issues = [] if passed else [ReviewIssue(kind="unclear_wording", detail="x")]
    state = {"review": Review(passed=passed, issues=issues), "review_round": round_}
    assert route_after_review(state) == expected


# --- templated fallback ----------
def test_fallback_narrative_passes_the_reviewers_rules():
    findings = [finding("high")]
    board = build_scoreboard(findings, [make_result("TC-1", TestStatus.FAILED)])
    narrative = fallback_narrative(Verdict.NOT_READY, board, findings)
    report = good_report(summary=narrative.summary, next_steps=narrative.next_steps)
    assert check_report(report) == []


# --- accessibility of the palette ----------
@pytest.mark.parametrize("fg, bg, minimum", theme.TEXT_PAIRS)
def test_every_text_colour_pair_meets_wcag_aa(fg, bg, minimum):
    assert theme.contrast_ratio(fg, bg) >= minimum, f"{fg} on {bg}"


def test_code_fills_in_glossary_terms_the_model_used_but_did_not_explain():
    from qa_agent.analysis.report_builder import assemble_report
    from qa_agent.models.report import ReportNarrative

    narrative = ReportNarrative(
        summary="One endpoint is broken.",
        next_steps=[NextStep(group="Fix now", text="Check for a regression.", effort="small")],
        glossary={"Endpoint": "the model's own wording"},  # explained, different case
    )
    report = assemble_report(
        verdict=Verdict.NOT_READY,
        narrative=narrative,
        findings=[],
        cases=[],
        results=[],
        notices=[],
    )
    assert report.glossary["Endpoint"] == "the model's own wording"  # model wins when it explains
    assert "endpoint" not in report.glossary  # not duplicated under another case
    assert "regression" in report.glossary  # code added the missing one
    assert not [i for i in check_report(report) if "glossary" in i.detail]


def test_a_failed_guess_can_never_produce_a_verified_finding():
    guess = make_case("TC-1").model_copy(update={"title": "Checkout page loads (assumed)"})
    result = make_result("TC-1", TestStatus.FAILED)
    draft = make_draft(["TC-1"], confidence="verified")
    (finding,) = build_findings([draft], [result], {"TC-1": guess})
    assert finding.confidence == Confidence.SUSPECTED  # the feature may simply not exist
    assert "assumed the feature exists" in finding.plain_explanation

    (finding,) = build_findings([draft], [result], {"TC-1": make_case("TC-1")})
    assert finding.confidence == Confidence.VERIFIED
