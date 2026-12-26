"""Unit tests for dynamic tool-calling loop, HITL pause, error recovery, and step budgets."""

from pathlib import Path

from sentinel_ops.agent import AgentDecision, AgentState, MissionAgent
from sentinel_ops.ingest import ingest_file
from sentinel_ops.schemas import IngestedDocument
from sentinel_ops.tools import ToolSpec


def test_agent_investigates_and_pauses_mid_flight_for_high_risk_quarantine() -> None:
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    agent = MissionAgent(max_steps=6)
    state = agent.run(doc)

    assert state.status == "AWAITING_APPROVAL"
    assert state.pending_tool_name == "quarantine_asset"
    assert len(state.steps) == 4
    assert [s.tool_name for s in state.steps] == [
        "query_asset_status",
        "check_ip_intel",
        "correlate_timeline",
        "quarantine_asset",
    ]
    assert state.steps[-1].paused_for_approval is True


def test_agent_recovers_gracefully_from_tool_error() -> None:
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    class RecoveringPlanner:
        def decide_next_step(
            self,
            doc: IngestedDocument,
            state: AgentState,
            tools: dict[str, ToolSpec],
        ) -> AgentDecision:
            if not state.steps:
                # Deliberately query an unknown asset to trigger KeyError
                return AgentDecision(
                    action="call_tool",
                    thought="Querying non-existent asset first.",
                    tool_name="query_asset_status",
                    arguments={"asset_id": "UAV-999"},
                )
            return AgentDecision(
                action="finish",
                thought="Recovered from missing asset error and finalized brief.",
                final_brief="Recovered cleanly after UAV-999 lookup error.",
            )

    state = MissionAgent(planner=RecoveringPlanner(), max_steps=4).run(doc)
    assert state.status == "COMPLETED"
    assert state.steps[0].error is not None
    assert "UAV-999" in state.steps[0].error
    assert "Recovered cleanly" in (state.final_brief or "")


def test_agent_enforces_max_steps_budget() -> None:
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    class RunawayPlanner:
        def decide_next_step(
            self,
            doc: IngestedDocument,
            state: AgentState,
            tools: dict[str, ToolSpec],
        ) -> AgentDecision:
            return AgentDecision(
                action="call_tool",
                thought="Looping forever...",
                tool_name="check_ip_intel",
                arguments={"ip": "198.51.100.77"},
            )

    state = MissionAgent(planner=RunawayPlanner(), max_steps=3).run(doc)
    assert state.status == "MAX_STEPS_EXCEEDED"
    assert len(state.steps) == 3
