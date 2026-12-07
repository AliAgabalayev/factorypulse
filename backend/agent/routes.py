"""FastAPI audit endpoints and resumable SSE delivery."""

import asyncio
from dataclasses import dataclass, field
import json
import logging
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.analytics.tools import run_tool

from .llm import BudgetError, OpenRouter, OpenRouterError
from .loop import INCIDENTS, run_audit
from .replay import KEY_PATTERN, load_latest, replay_events, restore_evidence, save_run

router = APIRouter(prefix="/api/audits")
logger = logging.getLogger(__name__)
TERMINAL = {"complete", "failed"}


class AuditRequest(BaseModel):
    incident_key: str | None = Field(default=None, pattern=f"^{KEY_PATTERN}$")
    candidate_id: str | None = Field(default=None, pattern=f"^{KEY_PATTERN}$")
    mode: Literal["live", "replay"]


@dataclass
class Audit:
    audit_id: str
    key: str
    mode: Literal["live", "replay"]
    status: str = "running"
    report: dict | None = None
    error: str | None = None
    replay_timestamp: str | None = None
    events: list[dict] = field(default_factory=list)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    task: asyncio.Task | None = None

    async def publish(self, event: dict) -> None:
        async with self.changed:
            self.events.append(event)
            if event["kind"] == "report":
                self.report = event["report"]
            self.changed.notify_all()

    async def finish(self, status: str, error: str | None = None) -> None:
        async with self.changed:
            self.status = status
            self.error = error
            self.changed.notify_all()

    def snapshot(self) -> dict:
        return {
            "audit_id": self.audit_id,
            "status": self.status,
            "mode": self.mode,
            "report": self.report,
            "error": self.error,
            "replay": self.mode == "replay",
            "replay_timestamp": self.replay_timestamp,
        }


AUDITS: dict[str, Audit] = {}


def _lookup(audit_id: str) -> Audit:
    audit = AUDITS.get(audit_id)
    if audit is None:
        raise HTTPException(404, "Audit not found.")
    return audit


async def _live(audit: Audit, client: OpenRouter) -> None:
    queue = asyncio.Queue()

    async def record():
        while (event := await queue.get()) is not None:
            await audit.publish(event)

    publisher = asyncio.create_task(record())
    try:
        try:
            outcome = await run_audit(audit.key, queue, audit_id=audit.audit_id, client=client)
        finally:
            queue.put_nowait(None)
            await publisher
        if outcome.completed:
            await asyncio.to_thread(save_run, audit.key, audit.audit_id, audit.events, outcome.evidence)
            await audit.finish("complete")
        else:
            await audit.finish("failed", outcome.error or "The model did not complete a turn.")
    except Exception as exc:
        logger.error("Audit runtime failed with %s", type(exc).__name__)
        await audit.finish("failed", "The audit could not be completed or saved.")


def _restore_evidence(run: dict) -> None:
    # Re-register every saved evidence object directly in backend.analytics.evidence.REGISTRY
    # so GET /api/evidence/{id} resolves immediately after a restart.
    restore_evidence(run)
    for item in (run.get("evidence") or {}).values():
        if not isinstance(item, dict) or "result" in item:
            continue
        try:
            run_tool(item["tool"], item["args"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Replay evidence is unavailable in the current analytics snapshot.")


async def _replay(audit: Audit, archived: dict) -> None:
    try:
        await asyncio.to_thread(_restore_evidence, archived)
        async for event in replay_events(archived):
            await audit.publish(event)
        await audit.finish("complete")
    except Exception as exc:
        logger.error("Audit replay failed with %s", type(exc).__name__)
        await audit.finish("failed", "The saved audit could not be replayed.")


@router.post("")
async def create_audit(body: AuditRequest) -> dict:
    if (body.incident_key is None) == (body.candidate_id is None):
        raise HTTPException(422, "Supply either incident_key or candidate_id.")
    key = body.incident_key or body.candidate_id
    if body.candidate_id:
        key = next((incident for incident, (_, entity, kpi) in INCIDENTS.items()
                    if body.candidate_id == f"{entity}:{kpi}"), key)
    audit_id = uuid4().hex
    audit = Audit(audit_id, key, body.mode)
    if body.mode == "replay":
        try:
            archived = await asyncio.to_thread(load_latest, key)
        except (OSError, ValueError):
            raise HTTPException(503, "The saved audit could not be read.") from None
        if archived is None:
            raise HTTPException(404, "No completed run is saved for this candidate.")
        audit.replay_timestamp = archived["timestamp"]
        audit.task = asyncio.create_task(_replay(audit, archived))
    else:
        client = OpenRouter()
        try:
            await asyncio.to_thread(client.check_ready)
        except BudgetError as exc:
            raise HTTPException(429, str(exc)) from None
        except (OpenRouterError, OSError) as exc:
            detail = str(exc) if isinstance(exc, OpenRouterError) else "The usage ledger is unavailable."
            raise HTTPException(503, detail) from None
        audit.task = asyncio.create_task(_live(audit, client))
    AUDITS[audit_id] = audit
    return {"audit_id": audit_id}


@router.get("/{audit_id}")
async def get_audit(audit_id: str) -> dict:
    return _lookup(audit_id).snapshot()


@router.get("/{audit_id}/events")
async def get_events(
    audit_id: str, last_event_id: Annotated[int | None, Header(ge=0)] = None,
) -> StreamingResponse:
    audit = _lookup(audit_id)

    async def stream():
        cursor = last_event_id or 0
        while True:
            heartbeat = False
            async with audit.changed:
                if cursor >= len(audit.events) and audit.status not in TERMINAL:
                    try:
                        await asyncio.wait_for(audit.changed.wait(), timeout=15)
                    except TimeoutError:
                        heartbeat = True
                events = audit.events[cursor:]
                done = audit.status in TERMINAL
            if heartbeat and not events and not done:
                yield ": keepalive\n\n"
            for event in events:
                cursor += 1
                yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False, allow_nan=False)}\n\n"
            if done:
                return

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
