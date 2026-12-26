# Sentinel Ops (`sentinel-ops`)

Autonomous mission triage agent and **Operator-in-the-Loop (HITL) Console** — combining **messy PDF/log ingestion**, a **dynamic multi-step tool-calling loop**, **durable SQLite WAL checkpointing**, and **live Server-Sent Events (SSE) streaming**.

## Architecture

```mermaid
flowchart LR
    RAW["Messy PDF / Raw Telemetry Logs"] --> ING["ingest.py<br/>Strip Noise + Entity & Lineage JSON"]
    ING --> AGENT["MissionAgent Loop (agent.py)<br/>Bounded Steps + Error Recovery"]
    AGENT -->|Read-Only Tools| RO["query_asset_status<br/>check_ip_intel<br/>correlate_timeline"]
    AGENT -->|High-Risk Tool<br/>quarantine_asset| CKPT[("SQLite WAL Checkpointer<br/>Survives Restarts")]
    CKPT -->|SSE text/event-stream| UI["Dark-Mode Operator Console<br/>(Air-Gap Ready HTML/JS)"]
    UI -->|Approve or Reject + Note| RESUME["agent.resume()<br/>Execute or Adapt -> Mission Brief"]
```

## Key Engineering Highlights

- **Messy Unstructured Ingestion (`src/sentinel_ops/ingest.py`):** Parses binary `.pdf` files (`pypdf`) and noisy raw telemetry logs, strips corrupted frames, extracts asset IDs, IPv4 addresses, timestamps, and severities, and preserves exact `page:N` / `line:N` lineage.
- **Dynamic Multi-Step Tool-Calling Loop (`src/sentinel_ops/agent.py`, `tools.py`):** Bounded `max_steps` agent loop with graceful tool-error recovery (records exceptions into step history so the planner pivots instead of crashing) and automatic mid-flight pause on any `high_risk=True` tool.
- **Durable SQLite WAL Checkpointing (`src/sentinel_ops/checkpoint.py`):** Persists both the ingested document and full `AgentState` to SQLite so paused runs survive container restarts and hours-long human approval waits.
- **Live SSE Streaming Operator Console (`src/sentinel_ops/api.py`, `static/index.html`):** Zero-CDN, air-gap-ready dark-mode UI streaming live agent steps over `text/event-stream` with interactive **Approve / Reject** operator controls.
- **Hardened Container & CI (`Dockerfile`, `.github/workflows/ci.yml`):** Multi-stage non-root `UID 10001` Docker build + GitHub Actions CI (`ruff`, `pytest`, `docker build`).

## Quickstart (Live Operator Console Demo)

```bash
uv sync
uv run ruff check . && uv run pytest -v

# Start the live Operator Console on http://127.0.0.1:8090
uv run uvicorn sentinel_ops.api:app --host 127.0.0.1 --port 8090
```

Open **`http://127.0.0.1:8090`** in your browser, click **Launch Triage Agent**, watch the live SSE steps pause at **AWAITING OPERATOR APPROVAL**, then click **Approve Quarantine** or **Reject & Adapt**!
