"""Run the real API with a scripted model and a fake shop, to click through everything.

    cd backend
    uv run python -m scripts.demo_server

Then open http://127.0.0.1:8001/docs, press "Authorize" and paste a token printed below.
Nothing here touches the network, and no API key is needed. Data is kept in
out/demo_data and wiped on every start.
"""

import shutil
from pathlib import Path

import uvicorn

from qa_agent.app import create_app
from qa_agent.config.settings import ApiToken, Settings
from qa_agent.models.enums import Environment
from tests.harness import fake_http_tool, scripted_llm

TOKENS = {
    "demo-admin": ApiToken(name="ada", role="admin"),
    "demo-lead": ApiToken(name="lee", role="qa_lead"),
    "demo-dev": ApiToken(name="dan", role="developer"),
    "demo-viewer": ApiToken(name="vic", role="viewer"),
}


def main() -> None:
    data = Path("out/demo_data")
    shutil.rmtree(data, ignore_errors=True)
    settings = Settings(
        data_dir=data, api_tokens=TOKENS, rate_limit_interval_s=0, app_name="QA Agent (demo)"
    )
    tool, _ = fake_http_tool()
    app = create_app(settings, llm=scripted_llm(), http_tool=tool, recon=False)
    target = app.state.repos.targets.create(
        name="Demo shop",
        base_url="https://shop.test",
        environment=Environment.STAGING,
        is_allowlisted=True,
    )

    print("\nDemo server ready: http://127.0.0.1:8001/docs")
    print(f"Target id (use it in POST /runs): {target.id}")
    for token, who in TOKENS.items():
        print(f"  token {token:12s} -> {who.role.value}")
    print('Try: POST /runs with scope ["api","functional"], then GET /runs/{id}/report/export\n')
    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")


if __name__ == "__main__":
    main()
