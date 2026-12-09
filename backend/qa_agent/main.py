"""ASGI entry point:  uv run uvicorn qa_agent.main:app --reload

No model is configured yet (the Claude adapter is the next step), so this app can be
inspected and its targets managed, but starting a run answers 503 until one is. To try
the complete flow now, run the demo server:  uv run python -m scripts.demo_server
"""

from qa_agent.app import create_app

app = create_app()
