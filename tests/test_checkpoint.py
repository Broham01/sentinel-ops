"""Tests for durable SQLite checkpointing across simulated server restarts."""

from pathlib import Path

import pytest

from sentinel_ops.agent import MissionAgent
from sentinel_ops.checkpoint import SQLiteCheckpointer
from sentinel_ops.ingest import ingest_file


def test_checkpoint_survives_restart_and_resumes_on_approve(tmp_path: Path) -> None:
    db_path = tmp_path / "sentinel.db"
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    # 1. Start run -> pauses mid-flight -> save checkpoint to SQLite
    store_before = SQLiteCheckpointer(db_path)
    paused = MissionAgent().run(doc)
    assert paused.status == "AWAITING_APPROVAL"
    store_before.save(doc, paused)

    # 2. Simulate full server restart with brand-new checkpointer + agent instances
    store_after = SQLiteCheckpointer(db_path)
    loaded_doc, loaded_state = store_after.load(paused.run_id)
    assert loaded_state.status == "AWAITING_APPROVAL"
    assert loaded_state.pending_tool_name == "quarantine_asset"

    # 3. Operator approves -> quarantine executes -> run completes and persists
    completed = MissionAgent().resume(
        loaded_doc,
        loaded_state,
        approved=True,
        operator_id="op.sahle",
        note="Verified hostile C2 link",
    )
    store_after.save(loaded_doc, completed)

    assert completed.status == "COMPLETED"
    quarantine_steps = [
        s
        for s in completed.steps
        if s.tool_name == "quarantine_asset" and not s.paused_for_approval
    ]
    assert len(quarantine_steps) == 1
    assert quarantine_steps[0].observation is not None
    assert quarantine_steps[0].observation["status"] == "QUARANTINED"
    assert quarantine_steps[0].observation["approved_by"] == "op.sahle"


def test_checkpoint_reject_skips_quarantine_and_adapts(tmp_path: Path) -> None:
    db_path = tmp_path / "sentinel.db"
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    store = SQLiteCheckpointer(db_path)
    paused = MissionAgent().run(doc)
    store.save(doc, paused)

    loaded_doc, loaded_state = SQLiteCheckpointer(db_path).load(paused.run_id)
    completed = MissionAgent().resume(
        loaded_doc,
        loaded_state,
        approved=False,
        operator_id="op.sahle",
        note="Scheduled red-team exercise",
    )
    store.save(loaded_doc, completed)

    assert completed.status == "COMPLETED"
    executed_quarantines = [
        s
        for s in completed.steps
        if s.tool_name == "quarantine_asset" and not s.paused_for_approval
    ]
    assert executed_quarantines == []
    assert "REJECTED by op.sahle" in (completed.final_brief or "")
    assert len(store.list_runs()) == 1


def test_loading_unknown_checkpoint_raises_key_error(tmp_path: Path) -> None:
    store = SQLiteCheckpointer(tmp_path / "sentinel.db")
    with pytest.raises(KeyError, match="missing-id"):
        store.load("missing-id")
