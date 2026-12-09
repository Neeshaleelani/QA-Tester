"""In-memory adapters for the wrapper's collaborators.

Used for tests and local development. The database and object store replace them
later without touching the wrapper, because it depends only on the Protocols.
"""

import threading

from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.safety import AgentEvent, EvidenceRef, sha256_hex


class InMemoryEvidenceStore:
    def __init__(self) -> None:
        self.items: dict[str, tuple[EvidenceRef, EvidenceKind, bytes]] = {}
        self._lock = threading.Lock()

    def save(self, run_id: str, kind: EvidenceKind, content: bytes, summary: str) -> EvidenceRef:
        with self._lock:
            evidence_id = f"ev-{len(self.items) + 1}"
            ref = EvidenceRef(
                id=evidence_id, sha256=sha256_hex(content), uri=f"memory://{run_id}/{evidence_id}"
            )
            self.items[evidence_id] = (ref, kind, content)
        return ref


class InMemoryEventSink:
    def __init__(self) -> None:
        self.events: list[AgentEvent] = []
        self._lock = threading.Lock()

    def record(self, event: AgentEvent) -> None:
        with self._lock:
            self.events.append(event)


class StaticSecretProvider:
    """Stand-in for the vault: maps a secret *name* to its value."""

    def __init__(self, secrets: dict[str, str] | None = None) -> None:
        self._secrets = secrets or {}

    def get(self, ref: str) -> str:
        return self._secrets[ref]
