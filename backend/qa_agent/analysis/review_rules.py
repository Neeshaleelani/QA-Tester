"""Deterministic reviewer checks (TR-10): claims need evidence, wording must be plain,
gaps must be listed with a reason.

Cheap rules run first. The LLM reviewer is only consulted if these pass, for the
subtle problems rules cannot see.
"""

import re

from qa_agent.analysis.jargon import terms_in
from qa_agent.analysis.report_builder import VERDICT_PHRASE
from qa_agent.models.enums import Confidence
from qa_agent.models.report import Coverage, Report, ReviewIssue

MAX_SENTENCE_WORDS = 25


_KEY = re.compile(r"\bQA-\d{3}\b")


def _writer_text(report: Report) -> str:
    parts = [report.summary, *(s.text for s in report.next_steps), *report.recommendations]
    return "\n".join(parts)


def check_report(report: Report) -> list[ReviewIssue]:
    issues: list[ReviewIssue] = []
    known_keys = {f.public_key for f in report.findings}
    text = _writer_text(report)

    # --- claims without evidence -----------------------------------------------------
    for f in report.findings:
        if f.confidence == Confidence.VERIFIED and not f.evidence_ids:
            issues.append(
                ReviewIssue(
                    kind="claim_without_evidence",
                    detail=f"{f.public_key} is Verified but has no evidence.",
                )
            )
    for key in sorted(set(_KEY.findall(text)) - known_keys):
        issues.append(
            ReviewIssue(
                kind="claim_without_evidence",
                detail=f"The text mentions {key}, which is not a finding.",
            )
        )

    # --- verdict must be stated, and must not be contradicted ----------------------------
    correct = VERDICT_PHRASE[report.verdict].lower()
    summary = report.summary.lower()
    if correct not in summary:
        issues.append(
            ReviewIssue(
                kind="unclear_wording", detail=f"The summary must state the verdict '{correct}'."
            )
        )
    for other in VERDICT_PHRASE.values():
        other = other.lower()
        if other != correct and other not in correct and other in summary:
            issues.append(
                ReviewIssue(
                    kind="unclear_wording",
                    detail=f"The summary says '{other}' but the verdict is '{correct}'.",
                )
            )

    # --- plain wording --------------------------------------------------------------------------
    for sentence in re.split(r"(?<=[.!?])\s+", report.summary.strip()):
        if len(sentence.split()) > MAX_SENTENCE_WORDS:
            issues.append(
                ReviewIssue(
                    kind="unclear_wording",
                    detail=f"Sentence over {MAX_SENTENCE_WORDS} words: '{sentence[:60]}...'",
                )
            )
    glossary = {k.lower() for k in report.glossary}
    for term in terms_in(text):
        if term not in glossary:
            issues.append(
                ReviewIssue(
                    kind="unclear_wording", detail=f"Explain the term '{term}' in the glossary."
                )
            )

    # --- gaps must be listed with a reason -------------------------------------------------------
    for row in report.coverage:
        if row.coverage != Coverage.TESTED and not row.reason:
            issues.append(
                ReviewIssue(
                    kind="missing_coverage", detail=f"The gap in '{row.area}' has no reason."
                )
            )
    return issues
