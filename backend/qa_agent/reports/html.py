"""Renders the final report as a single, self-contained HTML page."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from qa_agent.analysis.report_builder import VERDICT_PHRASE
from qa_agent.models.report import Report
from qa_agent.reports import theme

# autoescape=True is essential: finding text can contain content captured from the
# system under test (for example "<script>"), and must never be rendered as HTML.
_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=True,
    undefined=StrictUndefined,  # a typo in the template fails loudly instead of printing nothing
)

# Every status shows an icon AND a word; colour is never the only signal (WCAG).
_ICONS = {
    "critical": "✖",
    "high": "▲",
    "medium": "◆",
    "low": "●",
    "verified": "✔",
    "suspected": "?",
    "tested": "✔",
    "partly": "◐",
    "not_tested": "○",
    "passed": "✔",
    "failed": "✖",
    "flaky": "~",
    "ready": "✔",
    "ready_with_conditions": "▲",
    "not_ready": "✖",
}
_COVERAGE_LABEL = {"tested": "Tested", "partly": "Partly", "not_tested": "Not tested"}


def render_report(report: Report, *, run_id: str, target_url: str, environment: str) -> str:
    template = _env.get_template("report.html.j2")
    return template.render(
        report=report,
        meta={"run_id": run_id, "target_url": target_url, "environment": environment},
        theme=theme,
        icons=_ICONS,
        coverage_label=_COVERAGE_LABEL,
        verdict_phrase=VERDICT_PHRASE[report.verdict],
    )
