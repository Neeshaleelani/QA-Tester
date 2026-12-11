"""ASGI entry point:  uv run uvicorn qa_agent.main:app --reload

With no model key in .env, starting a run answers 503. To try the complete flow without
a key, run the demo server:  uv run python -m scripts.demo_server
"""

from qa_agent.app import create_app
from qa_agent.config.settings import Settings
from qa_agent.tools.browser import browser_available, make_browser_tool

# The real browser is used only when Chromium is installed (uv run playwright install chromium).
_settings = Settings()
app = create_app(
    _settings,
    browser_tool=make_browser_tool(light=_settings.browser_light) if browser_available() else None,
)
