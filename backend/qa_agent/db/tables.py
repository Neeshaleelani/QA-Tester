"""Database tables (SQLAlchemy 2.0).

A deliberate subset of the Backend Schema doc: enough to run, resume and read back a
run. Written so that moving from SQLite to PostgreSQL is a connection-string change
(plus Alembic migrations, which replace ``create_all`` before production).

Still to come from the doc: users, test_cases, finding_tests, metrics, report_reviews.
Deviations, on purpose:
* ids are UUID strings (portable across SQLite and PostgreSQL);
* test cases live in the saved plan JSON until the comparison feature needs rows;
* ``evidence`` has no ``finding_id``: the doc says evidence rows are never updated,
  and linking later would be an update. The link is ``findings.evidence_ids`` instead.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from qa_agent.models.enums import Environment, EvidenceKind, RunStatus, Verdict


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


def _enum(enum_cls: type) -> sa.Enum:
    # Stored as text with a CHECK constraint: the database rejects any other value.
    return sa.Enum(
        enum_cls,
        native_enum=False,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
        create_constraint=True,
    )


class Base(DeclarativeBase):
    pass


class TargetRow(Base):
    __tablename__ = "targets"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    base_url: Mapped[str] = mapped_column(sa.Text, nullable=False)
    environment: Mapped[Environment] = mapped_column(_enum(Environment), nullable=False)
    # Tools refuse any target where this is false.
    is_allowlisted: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    allow_destructive: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    auth_secret_ref: Mapped[str | None] = mapped_column(sa.Text)  # a vault NAME, never the secret
    notes: Mapped[str | None] = mapped_column(sa.Text)
    repo_url: Mapped[str | None] = mapped_column(sa.Text)  # public GitHub repo for code scanning
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    target_id: Mapped[str] = mapped_column(sa.ForeignKey("targets.id"), nullable=False)
    requested_by: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[RunStatus] = mapped_column(_enum(RunStatus), default=RunStatus.QUEUED)
    scope: Mapped[list[str]] = mapped_column(sa.JSON, nullable=False)
    approval_required: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=True)
    token_budget: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    tokens_used: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    tool_call_budget: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    tool_calls_used: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    verdict: Mapped[Verdict | None] = mapped_column(_enum(Verdict))  # null until final
    thread_id: Mapped[str] = mapped_column(sa.Text, nullable=False, unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(sa.Text, unique=True)
    error: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.Index("ix_runs_target_created", "target_id", sa.desc("created_at")),
        sa.Index("ix_runs_status", "status"),
    )


class TestPlanRow(Base):
    __tablename__ = "test_plans"
    __test__ = False

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(sa.ForeignKey("runs.id"), nullable=False)
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    risk_summary: Mapped[str] = mapped_column(sa.Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(sa.JSON, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="draft")
    decided_by: Mapped[str | None] = mapped_column(sa.Text)
    decided_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    feedback: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)

    __table_args__ = (sa.UniqueConstraint("run_id", "version"),)


class EvidenceRow(Base):
    """Append-only: a trigger rejects UPDATE (see ``session.install_triggers``)."""

    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(sa.ForeignKey("runs.id"), nullable=False)
    kind: Mapped[EvidenceKind] = mapped_column(_enum(EvidenceKind), nullable=False)
    summary: Mapped[str] = mapped_column(sa.Text, nullable=False)
    storage_uri: Mapped[str] = mapped_column(sa.Text, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    redacted: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)

    __table_args__ = (sa.Index("ix_evidence_run", "run_id"),)


class FindingRow(Base):
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(sa.ForeignKey("runs.id"), nullable=False)
    public_key: Mapped[str] = mapped_column(sa.String(16), nullable=False)  # e.g. QA-007
    severity: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    priority: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    confidence: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    title: Mapped[str] = mapped_column(sa.Text, nullable=False)
    area: Mapped[str] = mapped_column(sa.Text, nullable=False)
    evidence_ids: Mapped[list[str]] = mapped_column(sa.JSON, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(sa.JSON, nullable=False)  # the full Finding
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)

    __table_args__ = (
        sa.UniqueConstraint("run_id", "public_key"),
        sa.Index("ix_findings_order", "run_id", "severity", "priority"),
    )


class ReportRow(Base):
    """Reports are versioned: a rewrite creates a new row, never an edit."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(sa.ForeignKey("runs.id"), nullable=False)
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    verdict: Mapped[Verdict] = mapped_column(_enum(Verdict), nullable=False)
    summary_text: Mapped[str] = mapped_column(sa.Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(sa.JSON, nullable=False)
    html_uri: Mapped[str | None] = mapped_column(sa.Text)
    created_by: Mapped[str] = mapped_column(sa.Text, nullable=False, default="agent")
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)

    __table_args__ = (sa.UniqueConstraint("run_id", "version"),)


class AgentEventRow(Base):
    """Append-only trace of everything the agents did: the basis for replay."""

    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(sa.ForeignKey("runs.id"), nullable=False)
    agent: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    tool_name: Mapped[str | None] = mapped_column(sa.String(64))
    input: Mapped[dict[str, Any]] = mapped_column(sa.JSON, default=dict)  # redacted before storage
    output: Mapped[dict[str, Any]] = mapped_column(sa.JSON, default=dict)
    latency_ms: Mapped[int | None] = mapped_column(sa.Integer)
    error: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now)

    __table_args__ = (sa.Index("ix_events_run_created", "run_id", "created_at"),)
