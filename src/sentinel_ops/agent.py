"""Dynamic multi-step tool-calling agent loop with step budgets and error recovery."""

import uuid
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from sentinel_ops.schemas import IngestedDocument
from sentinel_ops.tools import ToolSpec, build_default_registry

RunStatus = Literal["RUNNING", "AWAITING_APPROVAL", "COMPLETED", "MAX_STEPS_EXCEEDED"]


class AgentDecision(BaseModel):
    action: Literal["call_tool", "finish"]
    thought: str
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    final_brief: str | None = None


class StepRecord(BaseModel):
    step: int
    thought: str
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    observation: dict[str, Any] | None = None
    error: str | None = None
    paused_for_approval: bool = False


class AgentState(BaseModel):
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    source_name: str
    status: RunStatus = "RUNNING"
    steps: list[StepRecord] = Field(default_factory=list)
    pending_tool_name: str | None = None
    pending_arguments: dict[str, Any] = Field(default_factory=dict)
    operator_feedback: str | None = None
    final_brief: str | None = None


class Planner(Protocol):
    def decide_next_step(
        self,
        doc: IngestedDocument,
        state: AgentState,
        tools: dict[str, ToolSpec],
    ) -> AgentDecision: ...


class HeuristicPlanner:
    """Deterministic multi-step planner for zero-network demos and unit tests.

    Investigates assets -> enriches IPs -> correlates timeline -> proposes
    high-risk quarantine (or finishes cleanly if operator rejected quarantine).
    """

    def decide_next_step(
        self,
        doc: IngestedDocument,
        state: AgentState,
        tools: dict[str, ToolSpec],
    ) -> AgentDecision:
        called = {s.tool_name for s in state.steps if s.tool_name and not s.paused_for_approval}

        if doc.unique_assets and "query_asset_status" not in called:
            target = doc.unique_assets[0]
            return AgentDecision(
                action="call_tool",
                thought=f"Checking live mission status for primary asset {target}.",
                tool_name="query_asset_status",
                arguments={"asset_id": target},
            )

        if doc.unique_ips and "check_ip_intel" not in called:
            ip = doc.unique_ips[0]
            return AgentDecision(
                action="call_tool",
                thought=f"Enriching suspicious IP {ip} against threat intelligence.",
                tool_name="check_ip_intel",
                arguments={"ip": ip},
            )

        if doc.unique_assets and "correlate_timeline" not in called:
            target = doc.unique_assets[0]
            return AgentDecision(
                action="call_tool",
                thought=f"Correlating event sequence on {target} to confirm attack chain.",
                tool_name="correlate_timeline",
                arguments={"asset_id": target},
            )

        # If high severity & not yet quarantined (and not rejected by operator), propose quarantine
        if (
            doc.highest_severity in {"HIGH", "CRITICAL"}
            and doc.unique_assets
            and "quarantine_asset" not in called
            and not (state.operator_feedback and "REJECTED" in state.operator_feedback)
        ):
            target = doc.unique_assets[0]
            return AgentDecision(
                action="call_tool",
                thought=(
                    f"Confirmed {doc.highest_severity} hostile activity targeting {target}. "
                    "Requesting operator approval to quarantine asset."
                ),
                tool_name="quarantine_asset",
                arguments={
                    "asset_id": target,
                    "reason": f"{doc.highest_severity} unsigned command & hostile IP correlation",
                },
            )

        summary = (
            f"Mission triage complete for {doc.source_name}. "
            f"Assets={doc.unique_assets}, IPs={doc.unique_ips}, "
            f"HighestSeverity={doc.highest_severity}."
        )
        if state.operator_feedback:
            summary += f" Operator note: {state.operator_feedback}"
        return AgentDecision(
            action="finish",
            thought="All investigative checks complete; compiling final Mission Brief.",
            final_brief=summary,
        )


class MissionAgent:
    """Bounded multi-step tool-calling agent with error recovery and HITL pause."""

    def __init__(
        self,
        *,
        planner: Planner | None = None,
        tools: dict[str, ToolSpec] | None = None,
        max_steps: int = 6,
    ) -> None:
        self.planner = planner or HeuristicPlanner()
        self.tools = tools or build_default_registry()
        self.max_steps = max_steps

    def run(self, doc: IngestedDocument, state: AgentState | None = None) -> AgentState:
        """Advance the agent loop until COMPLETED, AWAITING_APPROVAL, or MAX_STEPS_EXCEEDED."""
        st = state or AgentState(source_name=doc.source_name)
        st.status = "RUNNING"

        while len(st.steps) < self.max_steps:
            step_num = len(st.steps) + 1
            decision = self.planner.decide_next_step(doc, st, self.tools)

            if decision.action == "finish":
                st.steps.append(StepRecord(step=step_num, thought=decision.thought))
                st.final_brief = decision.final_brief or "Mission triage completed."
                st.status = "COMPLETED"
                return st

            tool = self.tools.get(decision.tool_name or "")
            if tool is None:
                st.steps.append(
                    StepRecord(
                        step=step_num,
                        thought=decision.thought,
                        tool_name=decision.tool_name,
                        arguments=decision.arguments,
                        error=f"Unknown tool: {decision.tool_name!r}",
                    )
                )
                continue

            # Pause mid-flight whenever the agent selects a high-risk mutating tool!
            if tool.high_risk:
                st.steps.append(
                    StepRecord(
                        step=step_num,
                        thought=decision.thought,
                        tool_name=tool.name,
                        arguments=decision.arguments,
                        paused_for_approval=True,
                    )
                )
                st.pending_tool_name = tool.name
                st.pending_arguments = dict(decision.arguments)
                st.status = "AWAITING_APPROVAL"
                return st

            # Execute read-only tool with graceful error recovery
            try:
                obs = tool.handler(**decision.arguments)
                st.steps.append(
                    StepRecord(
                        step=step_num,
                        thought=decision.thought,
                        tool_name=tool.name,
                        arguments=decision.arguments,
                        observation=obs,
                    )
                )
            except Exception as exc:
                st.steps.append(
                    StepRecord(
                        step=step_num,
                        thought=decision.thought,
                        tool_name=tool.name,
                        arguments=decision.arguments,
                        error=str(exc),
                    )
                )

        st.status = "MAX_STEPS_EXCEEDED"
        st.final_brief = "Stopped safely: maximum tool-calling step budget reached."
        return st

    def resume(
        self,
        doc: IngestedDocument,
        state: AgentState,
        *,
        approved: bool,
        operator_id: str,
        note: str = "",
    ) -> AgentState:
        """Resume a paused AWAITING_APPROVAL run after an operator Approve/Reject decision."""
        if state.status != "AWAITING_APPROVAL" or not state.pending_tool_name:
            raise ValueError(
                f"Run {state.run_id!r} is not awaiting approval (status={state.status})."
            )

        tool_name = state.pending_tool_name
        args = dict(state.pending_arguments)
        state.pending_tool_name = None
        state.pending_arguments = {}

        if approved:
            tool = self.tools[tool_name]
            obs = tool.handler(**args)
            obs["approved_by"] = operator_id
            state.operator_feedback = f"APPROVED by {operator_id}" + (f": {note}" if note else "")
            state.steps.append(
                StepRecord(
                    step=len(state.steps) + 1,
                    thought=f"Operator {operator_id} approved high-risk tool {tool_name}.",
                    tool_name=tool_name,
                    arguments=args,
                    observation=obs,
                )
            )
        else:
            state.operator_feedback = f"REJECTED by {operator_id}" + (f": {note}" if note else "")
            state.steps.append(
                StepRecord(
                    step=len(state.steps) + 1,
                    thought=f"Operator {operator_id} rejected {tool_name}; skipping containment.",
                    tool_name=None,
                    observation={"decision": "REJECTED", "operator": operator_id, "note": note},
                )
            )

        return self.run(doc, state)
