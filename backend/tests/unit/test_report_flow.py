"""End-to-end: from request to the final report, including the review loop and the
fallbacks that keep a report coming even when a model or the budget fails."""

from qa_agent.models.enums import Confidence, RunStatus, TestStatus, Verdict
from qa_agent.models.report import Coverage
from tests.harness import default_analyst, default_writer


def run(h, **kw):
    run_id, _, result = h.start(**kw)
    html = h.deps.report_store.versions[run_id][-1][1]
    return result, result["report_draft"], html


def writer_calls(h):
    return [u for agent, u in h.llm.calls if agent == "writer"]


# --- the report itself ----------
def test_full_run_produces_a_correct_report(make_harness):
    h = make_harness()
    result, report, html = run(h)

    assert result["status"] == RunStatus.COMPLETE
    assert result["review"].passed and result["review_round"] == 1  # clean on the first try
    assert report.unresolved_issues == []
    assert result["report_uri"].endswith(".html")
    assert report.verdict == Verdict.NOT_READY  # a Verified High finding (TC-005)

    keys = {f.test_ids[0]: f for f in report.findings}
    assert keys["TC-005"].confidence == Confidence.VERIFIED
    assert keys["TC-006"].confidence == Confidence.SUSPECTED  # flaky can never be verified
    assert [f.public_key for f in report.findings] == ["QA-001", "QA-002"]

    board = report.scoreboard
    assert (board.high, board.medium) == (1, 1)
    assert board.passed == 2 and board.failed == 1 and board.flaky == 1 and board.not_run == 2
    assert board.tests_planned == len(report.test_log) == 6

    (row,) = report.coverage  # every test case in the fake plan is in area "x"
    assert row.coverage == Coverage.PARTLY
    assert "blocked by safety rules" in row.reason and "Browser" in row.reason


def test_report_html_has_the_expected_structure(make_harness):
    h = make_harness()
    _, report, html = run(h)
    assert '<html lang="en">' in html
    assert "Not ready" in html
    for section in (
        "summary",
        "next",
        "coverage",
        "findings",
        "performance",
        "security",
        "working",
        "prevent",
        "glossary",
        "appendix",
    ):
        assert f'id="{section}"' in html
    assert "QA-001" in html and "Developer details" in html
    assert "Not tested" in html  # gaps are as visible as failures
    assert "ev-" in html  # findings link to their evidence ids


def test_every_finding_cites_evidence_that_exists(make_harness):
    h = make_harness()
    _, report, _ = run(h)
    for f in report.findings:
        assert f.evidence_ids and all(e in h.evidence.items for e in f.evidence_ids)


def test_text_captured_from_the_target_cannot_inject_html(make_harness):
    def analyst(user):
        out = default_analyst(user)
        out["findings"][0]["actual_result"] = "<script>alert(1)</script>"
        return out

    h = make_harness(analyst_handler=analyst)
    _, _, html = run(h)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# --- analyst: trust rules inside the real graph ----------
def test_invented_and_over_claimed_findings_are_corrected_by_code(make_harness):
    def analyst(user):
        out = default_analyst(user)
        out["findings"] = [f for f in out["findings"] if f["test_ids"] != ["TC-005"]]  # forgets one
        invented = dict(
            out["findings"][0], title="Totally invented", test_ids=["TC-001"]
        )  # passed test
        out["findings"].append(invented)
        out["findings"][0]["confidence"] = "verified"  # claims verified for the flaky TC-006
        return out

    h = make_harness(analyst_handler=analyst)
    _, report, _ = run(h)
    titles = [f.title for f in report.findings]
    assert "Totally invented" not in titles  # backed by a test that passed
    covered = {t for f in report.findings for t in f.test_ids}
    assert covered == {"TC-005", "TC-006"}  # the forgotten failure was added mechanically
    assert (
        next(f for f in report.findings if f.test_ids == ["TC-006"]).confidence
        == Confidence.SUSPECTED
    )


def test_clean_run_does_not_call_the_analyst_model(make_harness):
    plan = {
        "risk_summary": "r",
        "test_cases": [
            {
                "id": "TC-001",
                "test_type": "api",
                "area": "items",
                "title": "List items",
                "steps": ["s"],
                "expected_result": "e",
                "risk_level": "high",
            }
        ],
        "selected_testers": ["api"],
    }
    h = make_harness(plan_handler=lambda user: plan)
    _, report, html = run(h, scope=("api",))
    assert "analyst" not in {agent for agent, _ in h.llm.calls}  # nothing failed: no cost
    assert report.findings == [] and report.verdict == Verdict.READY
    assert "No problems were found" in html


# --- writer <-> reviewer loop ----------
def test_reviewer_sends_a_bad_draft_back_with_its_issues(make_harness):
    calls = {"n": 0}

    def writer(user):
        calls["n"] += 1
        good = default_writer(user)
        if calls["n"] == 1:
            good["summary"] = "We found some problems."  # forgets to state the verdict
        return good

    h = make_harness(writer_handler=writer)
    result, report, _ = run(h)
    assert calls["n"] == 2 and result["review_round"] == 2
    assert result["review"].passed
    assert "must state the verdict" in writer_calls(h)[1]  # the issue was fed back to the writer
    assert report.unresolved_issues == []


def test_review_stops_after_three_rounds_and_says_so_in_the_report(make_harness):
    h = make_harness(writer_handler=lambda user: {"summary": "Nothing to say.", "next_steps": []})
    result, report, html = run(h)
    assert result["review_round"] == 3 and len(writer_calls(h)) == 3
    assert result["status"] == RunStatus.COMPLETE  # still delivered
    assert report.unresolved_issues  # and the open issues are visible, not hidden
    assert "Review issue still open" in html


def test_llm_reviewer_can_reject_too(make_harness):
    calls = {"n": 0}

    def reviewer(user):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "passed": False,
                "issues": [{"kind": "unclear_wording", "detail": "Too vague."}],
            }
        return {"passed": True, "issues": []}

    h = make_harness(reviewer_handler=reviewer)
    result, _, _ = run(h)
    assert result["review_round"] == 2 and "Too vague." in writer_calls(h)[1]


def test_llm_reviewer_is_skipped_when_the_rules_already_fail(make_harness):
    h = make_harness(writer_handler=lambda user: {"summary": "Nothing.", "next_steps": []})
    run(h)
    assert "reviewer" not in {agent for agent, _ in h.llm.calls}  # no money spent on a doomed draft


# --- fallbacks: a report is always produced ----------
def test_analyst_failure_falls_back_to_mechanical_findings(make_harness):
    h = make_harness(analyst_handler=lambda user: {"findings": [{"bad": 1}]})
    result, report, _ = run(h)
    assert {t for f in report.findings for t in f.test_ids} == {"TC-005", "TC-006"}
    assert any("mechanically" in n for n in report.notices)
    assert result["status"] == RunStatus.COMPLETE


def test_writer_failure_falls_back_to_a_template(make_harness):
    h = make_harness(writer_handler=lambda user: {})
    result, report, _ = run(h)
    assert report.summary.startswith("Not ready.")
    assert any("template" in n for n in report.notices)
    assert result["review"].passed  # the fallback itself satisfies the reviewer's rules


def test_budget_stop_still_delivers_a_report_from_what_exists(make_harness):
    from qa_agent.models.request import Budgets

    h = make_harness()
    result, report, html = run(h, budgets=Budgets(token_budget=400, tool_call_budget=200))
    assert result["status"] == RunStatus.COMPLETE
    assert any("budget was reached" in n for n in report.notices)
    assert "budget was reached" in html  # a banner on the first page
    statuses = {r.test_id: r.status for r in result["test_results"]}
    assert len(statuses) == 6  # nothing silently dropped
    assert TestStatus.NOT_TESTED in statuses.values()
    assert report.verdict != Verdict.READY  # an incomplete run can never say "Ready"
