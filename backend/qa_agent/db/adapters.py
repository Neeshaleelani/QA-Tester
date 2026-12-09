"""Database- and storage-backed implementations of the collaborator Protocols.

These replace the in-memory classes from ``qa_agent.tools.memory`` and
``qa_agent.reports.store``. Nothing else in the system changes, which is the point of
depending on Protocols.
"""

import uuid

from qa_agent.db.repositories import Repositories
from qa_agent.models.enums import EvidenceKind
from qa_agent.models.report import Report
from qa_agent.storage.object_store import ObjectStore
from qa_agent.tools.safety import AgentEvent, EvidenceRef, sha256_hex


class SqlEvidenceStore:
    def __init__(self, repos: Repositories, objects: ObjectStore) -> None:
        self._repos = repos
        self._objects = objects

    def save(self, run_id: str, kind: EvidenceKind, content: bytes, summary: str) -> EvidenceRef:
        evidence_id = str(uuid.uuid4())
        digest = sha256_hex(content)
        # LLD: upload the file first, write the database row after the hash is known.
        uri = self._objects.put(f"evidence/{run_id}/{evidence_id}", content)
        self._repos.evidence.add(
            id=evidence_id, run_id=run_id, kind=kind, summary=summary, uri=uri, sha256=digest
        )
        return EvidenceRef(id=evidence_id, sha256=digest, uri=uri)


class SqlEventSink:
    def __init__(self, repos: Repositories) -> None:
        self._repos = repos

    def record(self, event: AgentEvent) -> None:
        self._repos.events.add(
            run_id=event.run_id,
            agent=event.agent,
            event_type=event.event_type,
            tool_name=event.tool_name,
            input=event.input,
            output=event.output,
            latency_ms=event.latency_ms,
            error=event.error,
        )


class SqlReportStore:
    def __init__(self, repos: Repositories, objects: ObjectStore) -> None:
        self._repos = repos
        self._objects = objects

    def save(self, run_id: str, report: Report, html: str) -> str:
        latest = self._repos.reports.latest(run_id)
        version = (latest.version if latest else 0) + 1
        uri = self._objects.put(f"reports/{run_id}/v{version}.html", html.encode("utf-8"))
        self._repos.reports.add_version(run_id, report, uri)
        return uri
