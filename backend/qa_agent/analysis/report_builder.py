"""Assembles the factual parts of the report from saved results.

The verdict, counts, coverage and test log are computed by code, never written by a
model, so they cannot disagree with the data. The Writer LLM only adds the plain-
English narrative on top.
"""

from collections import defaultdict

from qa_agent.analysis.jargon import glossary_for
from qa_agent.models.enums import Severity, TestStatus, Verdict
from qa_agent.models.finding import Finding
from qa_agent.models.plan import TestCase
from qa_agent.models.report import (
    Coverage,
    CoverageRow,
    NextStep,
    Report,
    ReportNarrative,
    Scoreboard,
    TestLogRow,
)
from qa_agent.models.results import TestResult

VERDICT_PHRASE = {
    Verdict.READY: "Ready",
    Verdict.READY_WITH_CONDITIONS: "Ready with conditions",
    Verdict.NOT_READY: "Not ready",
}

_OBSERVED = {TestStatus.PASSED, TestStatus.FAILED, TestStatus.FLAKY}


def compute_verdict(findings: list[Finding], results: list[TestResult]) -> Verdict:
    """Deterministic release verdict. Final release approval still belongs to a person.

    * Not ready: any Critical finding, or any Verified High finding.
    * Ready with conditions: any other finding, or any test that was not run.
    * Ready: no findings and nothing left untested.
    """
    if any(f.severity == Severity.CRITICAL for f in findings) or any(
        f.severity == Severity.HIGH and f.confidence.value == "verified" for f in findings
    ):
        return Verdict.NOT_READY
    if findings or any(r.status == TestStatus.NOT_TESTED for r in results):
        return Verdict.READY_WITH_CONDITIONS
    return Verdict.READY


def build_scoreboard(findings: list[Finding], results: list[TestResult]) -> Scoreboard:
    count = lambda status: sum(r.status == status for r in results)  # noqa: E731
    return Scoreboard(
        critical=sum(f.severity == Severity.CRITICAL for f in findings),
        high=sum(f.severity == Severity.HIGH for f in findings),
        medium=sum(f.severity == Severity.MEDIUM for f in findings),
        low=sum(f.severity == Severity.LOW for f in findings),
        tests_planned=len(results),
        passed=count(TestStatus.PASSED),
        failed=count(TestStatus.FAILED),
        flaky=count(TestStatus.FLAKY),
        not_run=count(TestStatus.NOT_TESTED) + count(TestStatus.SKIPPED),
    )


def build_coverage(cases: list[TestCase], results: list[TestResult]) -> list[CoverageRow]:
    by_id = {r.test_id: r for r in results}
    per_area: dict[str, list[TestResult]] = defaultdict(list)
    for case in cases:
        if case.id in by_id:
            per_area[case.area].append(by_id[case.id])

    rows = []
    for area, area_results in per_area.items():
        gaps = [r for r in area_results if r.status not in _OBSERVED]
        if not gaps:
            rows.append(CoverageRow(area=area, coverage=Coverage.TESTED))
            continue
        reasons = sorted({r.not_tested_reason or "no reason recorded" for r in gaps})
        kind = Coverage.NOT_TESTED if len(gaps) == len(area_results) else Coverage.PARTLY
        rows.append(CoverageRow(area=area, coverage=kind, reason="; ".join(reasons)))
    return rows


def build_test_log(cases: list[TestCase], results: list[TestResult]) -> list[TestLogRow]:
    by_id = {r.test_id: r for r in results}
    return [
        TestLogRow(
            test_id=c.id,
            title=c.title,
            test_type=c.test_type,
            area=c.area,
            status=by_id[c.id].status,
            actual_result=by_id[c.id].actual_result,
            evidence_ids=by_id[c.id].evidence_ids,
            not_tested_reason=by_id[c.id].not_tested_reason,
        )
        for c in cases
        if c.id in by_id
    ]


def fallback_narrative(
    verdict: Verdict, board: Scoreboard, findings: list[Finding]
) -> ReportNarrative:
    """Plain, templated narrative used when the Writer LLM is unavailable (e.g. budget hit)."""
    ran = board.passed + board.failed + board.flaky
    summary = (
        f"{VERDICT_PHRASE[verdict]}. We ran {ran} of {board.tests_planned} planned tests. "
        f"{board.passed} passed and {board.failed} failed. {board.not_run} were not run. "
        f"We found {len(findings)} problems. See the coverage table for what was not tested."
    )
    groups = {
        Severity.CRITICAL: "Fix now",
        Severity.HIGH: "Fix before release",
        Severity.MEDIUM: "Fix before release",
        Severity.LOW: "Fix later",
    }
    steps = [
        NextStep(group=groups[f.severity], text=f"{f.public_key}: {f.title}", effort="medium")
        for f in findings
    ]
    text = summary + " " + " ".join(s.text for s in steps)
    return ReportNarrative(summary=summary, next_steps=steps, glossary=glossary_for(text))


def working_well(cases: list[TestCase], results: list[TestResult]) -> list[str]:
    passed = {r.test_id for r in results if r.status == TestStatus.PASSED}
    return [f"{c.title} ({c.area})" for c in cases if c.id in passed]


def assemble_report(
    *,
    verdict: Verdict,
    narrative: ReportNarrative,
    findings: list[Finding],
    cases: list[TestCase],
    results: list[TestResult],
    notices: list[str],
) -> Report:
    # Code owns the definitions of known jargon: if the model used a term but forgot to
    # explain it, add our definition (the reviewer would otherwise reject the report).
    wording = "\n".join(
        [narrative.summary, *(s.text for s in narrative.next_steps), *narrative.recommendations]
    )
    explained = {k.lower() for k in narrative.glossary}
    glossary = dict(narrative.glossary) | {
        term: meaning for term, meaning in glossary_for(wording).items() if term not in explained
    }
    return Report(
        verdict=verdict,
        summary=narrative.summary,
        scoreboard=build_scoreboard(findings, results),
        notices=notices,
        next_steps=narrative.next_steps,
        coverage=build_coverage(cases, results),
        findings=findings,
        working_well=working_well(cases, results),
        recommendations=narrative.recommendations,
        glossary=glossary,
        test_log=build_test_log(cases, results),
    )
