"""Turns the Analyst's drafts into trustworthy findings.

This is where "the LLM proposes, code disposes" matters most. The model may be wrong
or may invent things, so code enforces the trust rules from the design:

* a finding must be backed by a test that actually failed or was flaky;
* its evidence ids come from those tests, never from the model's claim;
* it is Verified only when every backing test failed, evidence exists, and no backing test
  was based on an assumption about the site ("(assumed)" in its title): a failed guess
  may mean the feature simply does not exist;
* duplicates are merged, and every failed test ends up in some finding;
* the public key (QA-001...) and priority are assigned here, by rank.
"""

import re

from qa_agent.models.analysis import FindingDraft
from qa_agent.models.enums import Confidence, Severity, TestStatus
from qa_agent.models.finding import DeveloperNotes, Finding
from qa_agent.models.plan import TestCase
from qa_agent.models.results import TestResult

_SEVERITY_RANK = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}
_OBSERVED_PROBLEMS = {TestStatus.FAILED, TestStatus.FLAKY}
ASSUMED_NOTE = " Note: this check assumed the feature exists; please confirm it really does."


HEURISTIC_NOTE = (
    " Note: this came from a pattern check on the code and may be a false alarm;"
    " please confirm it by reading the code."
)


def is_assumed(case: TestCase | None) -> bool:
    return case is not None and "(assumed)" in case.title.lower()


def is_heuristic(case: TestCase | None) -> bool:
    return case is not None and "(heuristic)" in case.title.lower()


def problem_results(results: list[TestResult]) -> list[TestResult]:
    return [r for r in results if r.status in _OBSERVED_PROBLEMS]


def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def fallback_draft(case: TestCase, result: TestResult) -> FindingDraft:
    """Mechanical draft used when the model gave none for a failing test, or was unavailable."""
    flaky = result.status == TestStatus.FLAKY
    return FindingDraft(
        title=f"{case.title}: " + ("gave different results between runs" if flaky else "failed"),
        plain_explanation=(
            f"The check '{case.title}' in the {case.area} area did not behave as expected."
        ),
        business_impact="Not yet assessed. A person should review this finding.",
        severity=Severity.MEDIUM if flaky else case.risk_level,
        confidence=Confidence.SUSPECTED if flaky else Confidence.VERIFIED,
        area=case.area,
        reproduction_steps=case.steps,
        expected_result=case.expected_result,
        actual_result=result.actual_result or "No result recorded.",
        test_ids=[case.id],
        developer_notes=DeveloperNotes(
            likely_cause="Not analysed.",
            suggested_fix="Not analysed.",
            how_to_verify=f"Re-run test {case.id} and compare with the expected result.",
        ),
    )


def build_findings(
    drafts: list[FindingDraft], results: list[TestResult], cases: dict[str, TestCase]
) -> list[Finding]:
    by_id = {r.test_id: r for r in results}
    observed = {r.test_id: r for r in problem_results(results)}

    # 1. Keep only drafts backed by at least one really failing/flaky test; drop the rest.
    merged: list[dict] = []
    for draft in sorted(drafts, key=lambda d: _SEVERITY_RANK[d.severity]):
        backing = [t for t in dict.fromkeys(draft.test_ids) if t in observed]
        if not backing:
            continue  # invented, or points at a test that passed or was never run

        # 2. De-duplicate: same title, or shares a backing test with a kept finding.
        twin = next(
            (
                m
                for m in merged
                if _norm(m["draft"].title) == _norm(draft.title) or set(m["tests"]) & set(backing)
            ),
            None,
        )
        if twin:
            twin["tests"] = list(dict.fromkeys(twin["tests"] + backing))
            twin["wants_verified"] &= draft.confidence == Confidence.VERIFIED
        else:
            merged.append(
                {
                    "draft": draft,
                    "tests": backing,
                    "wants_verified": draft.confidence == Confidence.VERIFIED,
                }
            )

    # 3. Every failing test must appear in some finding: add mechanical ones for the rest.
    covered = {t for m in merged for t in m["tests"]}
    for test_id, result in observed.items():
        if test_id not in covered and test_id in cases:
            draft = fallback_draft(cases[test_id], result)
            merged.append(
                {
                    "draft": draft,
                    "tests": [test_id],
                    "wants_verified": draft.confidence == Confidence.VERIFIED,
                }
            )

    # 4. Build the final findings: evidence from tests, confidence by rule, rank and key by code.
    built = []
    for m in merged:
        evidence = sorted({e for t in m["tests"] for e in by_id[t].evidence_ids})
        all_failed = all(observed[t].status == TestStatus.FAILED for t in m["tests"])
        assumed = any(is_assumed(cases.get(t)) for t in m["tests"])
        heuristic = any(is_heuristic(cases.get(t)) for t in m["tests"])
        verified = (
            m["wants_verified"] and all_failed and bool(evidence) and not assumed and not heuristic
        )
        note = ASSUMED_NOTE if assumed else (HEURISTIC_NOTE if heuristic else "")
        built.append((m["draft"], m["tests"], evidence, verified, note))

    built.sort(key=lambda b: (_SEVERITY_RANK[b[0].severity], not b[3], b[1][0]))
    findings = []
    for rank, (d, tests, evidence, verified, note) in enumerate(built, start=1):
        findings.append(
            Finding(
                public_key=f"QA-{rank:03d}",
                title=d.title,
                plain_explanation=d.plain_explanation + note,
                business_impact=d.business_impact,
                severity=d.severity,
                priority=rank,
                confidence=Confidence.VERIFIED if verified else Confidence.SUSPECTED,
                area=d.area,
                reproduction_steps=d.reproduction_steps,
                expected_result=d.expected_result,
                actual_result=d.actual_result,
                evidence_ids=evidence,
                test_ids=tests,
                developer_notes=d.developer_notes,
            )
        )
    return findings
