"""Durable SQLite state checkpointer for long-running HITL agent runs.

Persists both the ingested document and full AgentState to disk (WAL mode) so
paused runs survive server restarts, container rescheduling, or hours-long waits
for human operator approval.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sentinel_ops.agent import AgentState
from sentinel_ops.schemas import IngestedDocument


class SQLiteCheckpointer:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_runs (
                    run_id TEXT PRIMARY KEY,
                    source_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    doc_json TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def save(self, doc: IngestedDocument, state: AgentState) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    run_id, source_name, status, doc_json, state_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    doc_json = excluded.doc_json,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (
                    state.run_id,
                    state.source_name,
                    state.status,
                    doc.model_dump_json(),
                    state.model_dump_json(),
                    now,
                ),
            )

    def load(self, run_id: str) -> tuple[IngestedDocument, AgentState]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT doc_json, state_json FROM agent_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown checkpoint run_id: {run_id!r}")
        return (
            IngestedDocument.model_validate_json(row[0]),
            AgentState.model_validate_json(row[1]),
        )

    def list_runs(self) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, source_name, status, updated_at
                FROM agent_runs
                ORDER BY updated_at DESC
                """
            ).fetchall()
        return [
            {
                "run_id": r[0],
                "source_name": r[1],
                "status": r[2],
                "updated_at": r[3],
            }
            for r in rows
        ]
