"""All database access lives here (LLD rule): nodes and routes never write SQL.

Each method opens a short transaction of its own, so worker threads never hold a
connection while they wait for a model or a network call.
"""

from __future__ import annotations  # `list` is also a method name here; keep annotations lazy

import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

from qa_agent.db.session import SessionFactory
from qa_agent.db.tables import (
    AgentEventRow,
    EvidenceRow,
    FindingRow,
    ReportRow,
    RunRow,
    TargetRow,
    TestPlanRow,
)
from qa_agent.models.enums import EvidenceKind, RunStatus, Verdict
from qa_agent.models.finding import Finding
from qa_agent.models.plan import TestPlan
from qa_agent.models.report import Report

# A run in one of these states had a worker on it. After a crash it is picked up again.
IN_FLIGHT = (
    RunStatus.PLANNING,
    RunStatus.RUNNING,
    RunStatus.ANALYSING,
    RunStatus.WRITING,
    RunStatus.REVIEWING,
)
FINISHED = (RunStatus.COMPLETE, RunStatus.FAILED, RunStatus.STOPPED)


def _now() -> datetime:
    return datetime.now(UTC)


class TargetRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def create(self, **fields: Any) -> TargetRow:
        with self._session() as s, s.begin():
            row = TargetRow(**fields)
            s.add(row)
        return row

    def get(self, target_id: str) -> TargetRow | None:
        with self._session() as s:
            return s.get(TargetRow, target_id)

    def list(self) -> list[TargetRow]:
        with self._session() as s:
            return list(s.scalars(sa.select(TargetRow).order_by(TargetRow.created_at)))

    def update(self, target_id: str, **fields: Any) -> TargetRow | None:
        with self._session() as s, s.begin():
            row = s.get(TargetRow, target_id)
            if row is None:
                return None
            for key, value in fields.items():
                setattr(row, key, value)
        return row


class RunRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def create(self, **fields: Any) -> RunRow:
        with self._session() as s, s.begin():
            run_id = _new_id()
            # The run id doubles as the LangGraph thread id used to resume the run.
            row = RunRow(id=run_id, thread_id=run_id, **fields)
            s.add(row)
        return row

    def get(self, run_id: str) -> RunRow | None:
        with self._session() as s:
            return s.get(RunRow, run_id)

    def by_idempotency_key(self, key: str) -> RunRow | None:
        with self._session() as s:
            return s.scalar(sa.select(RunRow).where(RunRow.idempotency_key == key))

    def list(
        self,
        *,
        status: RunStatus | None = None,
        target_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[RunRow]:
        query = sa.select(RunRow).order_by(RunRow.created_at.desc()).limit(limit).offset(offset)
        if status:
            query = query.where(RunRow.status == status)
        if target_id:
            query = query.where(RunRow.target_id == target_id)
        with self._session() as s:
            return list(s.scalars(query))

    def in_flight(self) -> list[RunRow]:
        with self._session() as s:
            return list(s.scalars(sa.select(RunRow).where(RunRow.status.in_(IN_FLIGHT))))

    def queued(self) -> list[RunRow]:
        with self._session() as s:
            return list(s.scalars(sa.select(RunRow).where(RunRow.status == RunStatus.QUEUED)))

    def transition(self, run_id: str, from_statuses: tuple[RunStatus, ...], to: RunStatus) -> bool:
        """Atomic compare-and-set. Returns False if the run was not in a ``from`` state, so
        two people approving the same plan cannot both succeed."""
        with self._session() as s, s.begin():
            result = s.execute(
                sa.update(RunRow)
                .where(RunRow.id == run_id, RunRow.status.in_(from_statuses))
                .values(status=to)
            )
        return result.rowcount == 1

    def sync(self, run_id: str, **fields: Any) -> None:
        with self._session() as s, s.begin():
            s.execute(sa.update(RunRow).where(RunRow.id == run_id).values(**fields))

    def finish(self, run_id: str, status: RunStatus, verdict: Verdict | None, error: str | None):
        self.sync(run_id, status=status, verdict=verdict, error=error, finished_at=_now())


class PlanRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def save_draft(self, run_id: str, version: int, plan: TestPlan) -> None:
        """Idempotent: a run resumed after a crash may save the same version again."""
        with self._session() as s, s.begin():
            exists = s.scalar(
                sa.select(TestPlanRow.id).where(
                    TestPlanRow.run_id == run_id, TestPlanRow.version == version
                )
            )
            if exists:
                return
            s.add(
                TestPlanRow(
                    run_id=run_id,
                    version=version,
                    risk_summary=plan.risk_summary,
                    content=plan.model_dump(mode="json"),
                )
            )

    def latest(self, run_id: str) -> TestPlanRow | None:
        with self._session() as s:
            return s.scalar(
                sa.select(TestPlanRow)
                .where(TestPlanRow.run_id == run_id)
                .order_by(TestPlanRow.version.desc())
                .limit(1)
            )

    def decide(self, run_id: str, status: str, by: str, feedback: str | None) -> None:
        """Record who approved or rejected the newest plan version."""
        latest = self.latest(run_id)
        if latest is None:
            return
        with self._session() as s, s.begin():
            s.execute(
                sa.update(TestPlanRow)
                .where(TestPlanRow.id == latest.id)
                .values(status=status, decided_by=by, decided_at=_now(), feedback=feedback)
            )


class EventRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def add(self, **fields: Any) -> int:
        with self._session() as s, s.begin():
            row = AgentEventRow(**fields)
            s.add(row)
            s.flush()
            return row.id

    def list_after(self, run_id: str, after_id: int = 0, limit: int = 200) -> list[AgentEventRow]:
        with self._session() as s:
            return list(
                s.scalars(
                    sa.select(AgentEventRow)
                    .where(AgentEventRow.run_id == run_id, AgentEventRow.id > after_id)
                    .order_by(AgentEventRow.id)
                    .limit(limit)
                )
            )


class EvidenceRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def add(self, *, id: str, run_id: str, kind: EvidenceKind, summary: str, uri: str, sha256: str):
        with self._session() as s, s.begin():
            s.add(
                EvidenceRow(
                    id=id,
                    run_id=run_id,
                    kind=kind,
                    summary=summary,
                    storage_uri=uri,
                    sha256=sha256,
                    redacted=True,
                )
            )

    def get(self, evidence_id: str) -> EvidenceRow | None:
        with self._session() as s:
            return s.get(EvidenceRow, evidence_id)

    def get_many(self, ids: list[str]) -> list[EvidenceRow]:
        with self._session() as s:
            return list(s.scalars(sa.select(EvidenceRow).where(EvidenceRow.id.in_(ids))))


class FindingRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def replace_for_run(self, run_id: str, findings: list[Finding]) -> None:
        """Findings are rebuilt as a set, so saving twice (after a resume) is harmless."""
        with self._session() as s, s.begin():
            s.execute(sa.delete(FindingRow).where(FindingRow.run_id == run_id))
            for f in findings:
                s.add(
                    FindingRow(
                        run_id=run_id,
                        public_key=f.public_key,
                        severity=f.severity.value,
                        priority=f.priority,
                        confidence=f.confidence.value,
                        title=f.title,
                        area=f.area,
                        evidence_ids=f.evidence_ids,
                        content=f.model_dump(mode="json"),
                    )
                )

    def get(self, finding_id: str) -> FindingRow | None:
        with self._session() as s:
            return s.get(FindingRow, finding_id)

    def list_for_run(self, run_id: str) -> list[FindingRow]:
        with self._session() as s:
            return list(
                s.scalars(
                    sa.select(FindingRow)
                    .where(FindingRow.run_id == run_id)
                    .order_by(FindingRow.priority)
                )
            )


class ReportRepo:
    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    def add_version(self, run_id: str, report: Report, html_uri: str | None) -> int:
        with self._session() as s, s.begin():
            current = s.scalar(
                sa.select(sa.func.max(ReportRow.version)).where(ReportRow.run_id == run_id)
            )
            version = (current or 0) + 1
            s.add(
                ReportRow(
                    run_id=run_id,
                    version=version,
                    verdict=report.verdict,
                    summary_text=report.summary,
                    content=report.model_dump(mode="json"),
                    html_uri=html_uri,
                )
            )
            return version

    def latest(self, run_id: str) -> ReportRow | None:
        with self._session() as s:
            return s.scalar(
                sa.select(ReportRow)
                .where(ReportRow.run_id == run_id)
                .order_by(ReportRow.version.desc())
                .limit(1)
            )


def _new_id() -> str:
    return str(uuid.uuid4())


class Repositories:
    """One handle bundling every repository, built from a session factory."""

    def __init__(self, session: SessionFactory) -> None:
        self.targets = TargetRepo(session)
        self.runs = RunRepo(session)
        self.plans = PlanRepo(session)
        self.events = EventRepo(session)
        self.evidence = EvidenceRepo(session)
        self.findings = FindingRepo(session)
        self.reports = ReportRepo(session)
