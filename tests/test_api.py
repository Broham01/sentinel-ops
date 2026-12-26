"""API tests for the Sentinel Ops Operator Console, SSE stream, and HITL decision flow."""

from pathlib import Path

from fastapi.testclient import TestClient

from sentinel_ops.api import create_app


def test_operator_console_html_and_health(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.db"))
    assert client.get("/health").status_code == 200
    page = client.get("/")
    assert page.status_code == 200
    assert "SENTINEL OPS" in page.text


def test_start_sse_stream_and_approve_decision_end_to_end(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.db"))

    # 1. Start run with built-in noisy mission_incident_log.txt
    started = client.post("/runs/start", json={"source_name": "mission_incident_log.txt"})
    assert started.status_code == 200
    body = started.json()
    run_id = body["run_id"]
    assert body["state"]["status"] == "AWAITING_APPROVAL"
    assert body["state"]["pending_tool_name"] == "quarantine_asset"

    # 2. Verify live SSE stream emits ingested + step + status events
    sse = client.get(f"/runs/{run_id}/stream")
    assert sse.status_code == 200
    assert "text/event-stream" in sse.headers["content-type"]
    assert "event: ingested" in sse.text
    assert "event: step" in sse.text
    assert "event: status" in sse.text
    assert "AWAITING_APPROVAL" in sse.text

    # 3. Submit operator approval and confirm completion persists in SQLite
    decided = client.post(
        f"/runs/{run_id}/decision",
        json={"approved": True, "operator_id": "op.sahle", "note": "Verified hostile C2"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "COMPLETED"

    # 4. Reload run from durable SQLite checkpointer
    reloaded = client.get(f"/runs/{run_id}")
    assert reloaded.status_code == 200
    assert reloaded.json()["state"]["status"] == "COMPLETED"
