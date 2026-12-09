"""Run the whole pipeline once (fake LLM, fake web server) and write the report to disk.

    cd backend
    uv run python -m scripts.demo_report

Then open backend/out/sample_report.html in a browser.
"""

from pathlib import Path

from tests.harness import build_harness


def main() -> None:
    harness = build_harness()
    run_id, _, result = harness.start()
    html = harness.deps.report_store.versions[run_id][-1][1]

    out = Path("out")
    out.mkdir(exist_ok=True)
    target = out / "sample_report.html"
    target.write_text(html, encoding="utf-8")

    report = result["report_draft"]
    print(f"Verdict: {report.verdict.value}")
    print(f"Findings: {[f.public_key for f in report.findings]}")
    print(f"Review rounds: {result['review_round']}  Tokens: {result['budget_used']['tokens']}")
    print(f"Report written to: {target.resolve()}")


if __name__ == "__main__":
    main()
