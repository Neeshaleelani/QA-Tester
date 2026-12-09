from fastapi.testclient import TestClient

from qa_agent.app import create_app
from qa_agent.config.settings import Settings


def test_health(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["llm_configured"] is False  # no model configured yet
