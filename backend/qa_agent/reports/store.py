"""Where finished reports are saved. In memory for now; object storage later."""

import threading
from typing import Protocol

from qa_agent.models.report import Report


class ReportStore(Protocol):
    def save(self, run_id: str, report: Report, html: str) -> str:
        """Save a new report version and return its address."""
        ...


class InMemoryReportStore:
    def __init__(self) -> None:
        self.versions: dict[str, list[tuple[Report, str]]] = {}
        self._lock = threading.Lock()

    def save(self, run_id: str, report: Report, html: str) -> str:
        with self._lock:
            versions = self.versions.setdefault(run_id, [])
            versions.append((report, html))  # versions are appended, never edited
            return f"memory://{run_id}/report/v{len(versions)}.html"
