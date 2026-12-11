"""REST endpoints (LLD "API endpoints and persistence"). Every endpoint checks the
caller's role. Business rules live in ``RunService``; routes only translate."""

import json
import time
from collections.abc import Iterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from qa_agent.api import auth
from qa_agent.api.schemas import (
    CreateRunBody,
    EvidenceOut,
    FindingOut,
    PlanDecisionBody,
    PlanOut,
    RunDetail,
    RunOut,
    TargetIn,
    TargetOut,
    TargetPatch,
)
from qa_agent.db.repositories import FINISHED, Repositories
from qa_agent.models.enums import RunStatus
from qa_agent.services.run_service import NewRun, RunService, ServiceError
from qa_agent.storage.object_store import IntegrityError, ObjectStore, read_verified
from qa_agent.tools.frames import FRAMES

router = APIRouter()


def repos(request: Request) -> Repositories:
    return request.app.state.repos


def service(request: Request) -> RunService:
    return request.app.state.service


def objects(request: Request) -> ObjectStore:
    return request.app.state.objects


Repos = Annotated[Repositories, Depends(repos)]
Service = Annotated[RunService, Depends(service)]


def _run_or_404(r: Repositories, run_id: str):
    run = r.runs.get(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


# ---------------------------------------------------------------------------- runs
@router.post("/runs", response_model=RunOut, status_code=201, tags=["runs"])
def create_run(
    body: CreateRunBody,
    response: Response,
    svc: Service,
    user: auth.User = auth.AS_LEAD,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
):
    """Create a run. Sending the same ``Idempotency-Key`` again returns the original run."""
    run, created = svc.create_run(
        target_id=body.target_id,
        new=NewRun(
            scope=body.scope,
            approval_required=body.approval_required,
            token_budget=body.token_budget,
            tool_call_budget=body.tool_call_budget,
        ),
        requested_by=user.name,
        idempotency_key=idempotency_key,
    )
    if not created:
        response.status_code = 200
    return run


@router.get("/runs", response_model=list[RunOut], tags=["runs"])
def list_runs(
    r: Repos,
    status: RunStatus | None = None,
    target_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: auth.User = auth.AS_ANY,
):
    return r.runs.list(status=status, target_id=target_id, limit=limit, offset=offset)


@router.get("/runs/compare", tags=["runs"])
def compare_runs(a: str, b: str, _: auth.User = auth.AS_LEAD):
    raise HTTPException(501, "Comparing runs is planned for Release 2.")


@router.get("/runs/{run_id}", response_model=RunDetail, tags=["runs"])
def get_run(run_id: str, r: Repos, _: auth.User = auth.AS_ANY):
    run = _run_or_404(r, run_id)
    plan = r.plans.latest(run_id)
    detail = RunDetail.model_validate(run)
    detail.plan = PlanOut.model_validate(plan) if plan else None
    return detail


@router.get("/runs/{run_id}/frames", tags=["runs"])
def run_frames(
    run_id: str,
    r: Repos,
    after: int = Query(0, ge=0, description="Only screenshots with a larger sequence number"),
    _: auth.User = auth.AS_LEAD,
):
    """Recent browser screenshots of the run, for the live view. Kept in memory only."""
    _run_or_404(r, run_id)
    frames = FRAMES.since(run_id, after)
    return {"frames": frames, "latest": frames[-1]["seq"] if frames else after}


@router.get("/runs/{run_id}/events", tags=["runs"])
def run_events(
    run_id: str,
    r: Repos,
    after: int = Query(0, ge=0, description="Only events with a larger id"),
    follow: bool = Query(True, description="Keep the stream open until the run finishes"),
    _: auth.User = auth.AS_LEAD,
):
    """Live progress as server-sent events. Reconnect with ``after=<last id>`` to resume."""
    _run_or_404(r, run_id)

    def stream() -> Iterator[str]:
        last = after
        while True:
            batch = r.events.list_after(run_id, last)
            for e in batch:
                last = e.id
                payload = {
                    "id": e.id,
                    "agent": e.agent,
                    "event_type": e.event_type,
                    "tool_name": e.tool_name,
                    "input": e.input,
                    "output": e.output,
                    "latency_ms": e.latency_ms,
                    "error": e.error,
                    "created_at": e.created_at.isoformat(),
                }
                yield f"id: {e.id}\nevent: {e.event_type}\ndata: {json.dumps(payload)}\n\n"
            run = r.runs.get(run_id)
            if not follow or (not batch and run and run.status in FINISHED):
                yield f"event: end\ndata: {json.dumps({'status': run.status.value})}\n\n"
                return
            if not batch:
                yield ": keep-alive\n\n"
                time.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/runs/{run_id}/plan/approve", status_code=202, tags=["runs"])
def approve_plan(run_id: str, svc: Service, user: auth.User = auth.AS_LEAD):
    svc.approve_plan(run_id, user.name)
    return {"status": "approved"}


@router.post("/runs/{run_id}/plan/reject", status_code=202, tags=["runs"])
def reject_plan(
    run_id: str,
    body: PlanDecisionBody,
    svc: Service,
    edit: bool = False,
    user: auth.User = auth.AS_LEAD,
):
    """Reject the plan, or ask for an edit (``?edit=true``). Feedback goes back to the planner."""
    svc.reject_plan(run_id, user.name, body.feedback, edit=edit)
    return {"status": "edit requested" if edit else "rejected"}


@router.post("/runs/{run_id}/stop", status_code=202, tags=["runs"])
def stop_run(run_id: str, svc: Service, _: auth.User = auth.AS_LEAD):
    svc.stop(run_id)
    return {"status": "stopping"}


# ------------------------------------------------------------------------- reports
@router.get("/runs/{run_id}/report", tags=["reports"])
def get_report(run_id: str, r: Repos, _: auth.User = auth.AS_ANY):
    _run_or_404(r, run_id)
    report = r.reports.latest(run_id)
    if report is None:
        raise HTTPException(404, "the report is not ready yet")
    return {"version": report.version, "verdict": report.verdict.value, "report": report.content}


@router.get("/runs/{run_id}/report/export", tags=["reports"])
def export_report(
    run_id: str,
    r: Repos,
    store: Annotated[ObjectStore, Depends(objects)],
    format: Literal["html", "pdf", "docx"] = "html",
    _: auth.User = auth.AS_ANY,
):
    _run_or_404(r, run_id)
    if format != "html":
        raise HTTPException(501, f"{format} export is not built yet; html is available.")
    report = r.reports.latest(run_id)
    if report is None or not report.html_uri:
        raise HTTPException(404, "the report is not ready yet")
    return Response(
        store.get(report.html_uri),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="qa-report-{run_id[:8]}.html"'},
    )


# ------------------------------------------------------------------------- findings
@router.get("/findings/{finding_id}", response_model=FindingOut, tags=["findings"])
def get_finding(finding_id: str, r: Repos, _: auth.User = auth.AS_ANY):
    row = r.findings.get(finding_id)
    if row is None:
        raise HTTPException(404, "finding not found")
    evidence = r.evidence.get_many(row.evidence_ids)
    return FindingOut(
        id=row.id,
        run_id=row.run_id,
        public_key=row.public_key,
        severity=row.severity,
        priority=row.priority,
        confidence=row.confidence,
        title=row.title,
        finding=row.content,
        evidence=[EvidenceOut.model_validate(e) for e in evidence],
    )


@router.get("/runs/{run_id}/findings", response_model=list[dict], tags=["findings"])
def list_findings(run_id: str, r: Repos, _: auth.User = auth.AS_ANY):
    _run_or_404(r, run_id)
    return [
        {
            "id": f.id,
            "public_key": f.public_key,
            "severity": f.severity,
            "priority": f.priority,
            "confidence": f.confidence,
            "title": f.title,
        }
        for f in r.findings.list_for_run(run_id)
    ]


@router.post("/findings/{finding_id}/rerun", tags=["findings"])
def rerun_finding(finding_id: str, _: auth.User = auth.AS_ENGINEER):
    raise HTTPException(501, "Re-running a single finding is planned for Release 2.")


@router.get("/evidence/{evidence_id}", tags=["findings"])
def get_evidence(
    evidence_id: str,
    r: Repos,
    store: Annotated[ObjectStore, Depends(objects)],
    _: auth.User = auth.AS_ENGINEER,
):
    """The stored evidence, re-checked against its SHA-256 hash on every read."""
    row = r.evidence.get(evidence_id)
    if row is None:
        raise HTTPException(404, "evidence not found")
    try:
        content = read_verified(store, row.storage_uri, row.sha256)
    except IntegrityError as exc:
        raise HTTPException(500, f"evidence failed its integrity check: {exc}") from exc
    return Response(
        content, media_type="text/plain; charset=utf-8", headers={"X-Content-SHA256": row.sha256}
    )


# -------------------------------------------------------------------------- targets
@router.get("/targets", response_model=list[TargetOut], tags=["targets"])
def list_targets(r: Repos, _: auth.User = auth.AS_LEAD):
    return r.targets.list()


@router.post("/targets", response_model=TargetOut, status_code=201, tags=["targets"])
def create_target(body: TargetIn, r: Repos, _: auth.User = auth.AS_ADMIN):
    return r.targets.create(**body.model_dump())


@router.patch("/targets/{target_id}", response_model=TargetOut, tags=["targets"])
def patch_target(
    target_id: str,
    body: TargetPatch,
    r: Repos,
    _: auth.User = auth.AS_ADMIN,
):
    row = r.targets.update(target_id, **body.model_dump(exclude_unset=True))
    if row is None:
        raise HTTPException(404, "target not found")
    return row


__all__ = ["ServiceError", "router"]
