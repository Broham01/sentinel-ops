"""FastAPI server with live SSE streaming, durable SQLite checkpoints, and Operator Console."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from sentinel_ops import __version__
from sentinel_ops.agent import AgentState, MissionAgent
from sentinel_ops.checkpoint import SQLiteCheckpointer
from sentinel_ops.ingest import ingest_log_text
from sentinel_ops.schemas import IngestedDocument

STATIC_DIR = Path(__file__).with_name("static")
DEFAULT_SAMPLE = (
    Path(__file__).resolve().parents[2] / "data" / "samples" / "mission_incident_log.txt"
)


class StartRunRequest(BaseModel):
    source_name: str = Field(default="mission_incident_log.txt", min_length=1)
    raw_text: str | None = None


class StartRunResponse(BaseModel):
    run_id: str
    doc: IngestedDocument
    state: AgentState


class OperatorDecisionRequest(BaseModel):
    approved: bool
    operator_id: str = Field(min_length=2)
    note: str = ""


def _format_sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def create_app(db_path: Path | None = None) -> FastAPI:
    store = SQLiteCheckpointer(db_path or Path("data/sentinel_ops.db"))
    agent = MissionAgent()

    app = FastAPI(
        title="Sentinel Ops",
        version=__version__,
        description="Autonomous mission triage with SSE streaming & SQLite HITL checkpointing.",
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    async def operator_console() -> HTMLResponse:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(content=html)

    @app.get("/runs")
    async def list_runs() -> dict[str, object]:
        return {"runs": store.list_runs()}

    @app.get("/runs/{run_id}", response_model=StartRunResponse)
    async def get_run(run_id: str) -> StartRunResponse:
        try:
            doc, state = store.load(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return StartRunResponse(run_id=state.run_id, doc=doc, state=state)

    @app.post("/runs/start", response_model=StartRunResponse)
    async def start_run(req: StartRunRequest) -> StartRunResponse:
        raw = req.raw_text
        if raw is None or not raw.strip():
            raw = DEFAULT_SAMPLE.read_text(encoding="utf-8")
        doc = ingest_log_text(req.source_name, raw)
        state = agent.run(doc)
        store.save(doc, state)
        return StartRunResponse(run_id=state.run_id, doc=doc, state=state)

    @app.get("/runs/{run_id}/stream")
    async def stream_run(run_id: str) -> StreamingResponse:
        try:
            doc, state = store.load(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def event_generator() -> AsyncIterator[str]:
            yield _format_sse(
                "ingested",
                {
                    "source_name": doc.source_name,
                    "dropped_noise_units": doc.dropped_noise_units,
                    "unique_assets": doc.unique_assets,
                    "unique_ips": doc.unique_ips,
                    "highest_severity": doc.highest_severity,
                },
            )
            for step in state.steps:
                yield _format_sse("step", step.model_dump())
                await asyncio.sleep(0.05)
            yield _format_sse(
                "status",
                {
                    "run_id": state.run_id,
                    "status": state.status,
                    "pending_tool_name": state.pending_tool_name,
                    "pending_arguments": state.pending_arguments,
                    "final_brief": state.final_brief,
                },
            )

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @app.post("/runs/{run_id}/decision", response_model=AgentState)
    async def submit_decision(run_id: str, req: OperatorDecisionRequest) -> AgentState:
        try:
            doc, state = store.load(run_id)
            updated = agent.resume(
                doc,
                state,
                approved=req.approved,
                operator_id=req.operator_id,
                note=req.note,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        store.save(doc, updated)
        return updated

    return app


app = create_app()
