"""Pytest fixtures. The harness itself lives in tests/harness.py."""

import pytest

from qa_agent.models.request import Budgets
from qa_agent.tools.memory import StaticSecretProvider
from tests.harness import build_harness


@pytest.fixture
def make_harness():
    return build_harness


@pytest.fixture
def small_budget():
    return Budgets(token_budget=10_000, tool_call_budget=1)


# ---------------------------------------------------------------- API test environment
from dataclasses import dataclass  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from qa_agent.app import create_app  # noqa: E402
from qa_agent.config.settings import ApiToken, Settings  # noqa: E402
from tests.harness import SECRET, fake_http_tool, scripted_llm  # noqa: E402

# Tests must not depend on a developer's real .env (it may hold live API keys).
Settings.model_config["env_file"] = None

TOKENS = {
    "tok-admin": ApiToken(name="ada", role="admin"),
    "tok-lead": ApiToken(name="lee", role="qa_lead"),
    "tok-dev": ApiToken(name="dan", role="developer"),
    "tok-view": ApiToken(name="vic", role="viewer"),
}


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@dataclass
class ApiEnv:
    client: TestClient
    app: object
    llm: object
    http_seen: list
    data_dir: object

    def wait(self) -> None:
        self.app.state.service.wait_idle(timeout=30)

    def make_target(self, **over) -> str:
        body = {
            "name": "Shop",
            "base_url": "https://shop.test",
            "environment": "staging",
            "is_allowlisted": True,
            "auth_secret_ref": None,
        }
        body.update(over)
        r = self.client.post("/targets", json=body, headers=auth("tok-admin"))
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def start_run(self, target_id, *, approval=False, token="tok-lead", key=None, **over):
        headers = auth(token) | ({"Idempotency-Key": key} if key else {})
        body = {
            "target_id": target_id,
            "scope": ["api", "functional"],
            "approval_required": approval,
        } | over
        return self.client.post("/runs", json=body, headers=headers)

    def run(self, run_id, token="tok-lead"):
        return self.client.get(f"/runs/{run_id}", headers=auth(token)).json()


def build_api_env(
    data_dir, *, llm_handlers=None, configured=True, tokens=TOKENS, repo_tool=None, **settings_kw
):
    llm = scripted_llm(**(llm_handlers or {}))
    tool, seen = fake_http_tool()
    settings = Settings(
        data_dir=data_dir, api_tokens=tokens, rate_limit_interval_s=0, **settings_kw
    )
    app = create_app(
        settings,
        llm=llm if configured else None,
        http_tool=tool,
        repo_tool=repo_tool,
        recon=False,
        secrets=StaticSecretProvider({"shop-login": SECRET}),
    )
    client = TestClient(app)
    client.__enter__()  # runs the lifespan: startup resume, shutdown on close
    return ApiEnv(client, app, llm, seen, data_dir)


@pytest.fixture
def api(tmp_path):
    env = build_api_env(tmp_path)
    yield env
    env.client.__exit__(None, None, None)
