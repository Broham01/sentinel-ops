"""Mission tool registry separating read-only investigation tools from high-risk actions."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    high_risk: bool
    handler: Callable[..., dict[str, Any]]


ASSET_REGISTRY: dict[str, dict[str, Any]] = {
    "UAV-07": {
        "asset_id": "UAV-07",
        "sector": "NORTH-4",
        "mission_state": "ACTIVE_PATROL",
        "firmware_signed": False,
        "link_status": "DEGRADED",
    },
    "ENCLAVE-GW-02": {
        "asset_id": "ENCLAVE-GW-02",
        "sector": "NORTH-4",
        "mission_state": "RELAY_ACTIVE",
        "egress_anomaly": True,
        "bytes_last_60s": 48_291_004,
    },
}

IP_INTEL: dict[str, dict[str, Any]] = {
    "198.51.100.77": {
        "ip": "198.51.100.77",
        "classification": "HOSTILE_C2",
        "risk_score": 96,
        "known_malicious": True,
    },
    "203.0.113.88": {
        "ip": "203.0.113.88",
        "classification": "EXFIL_DROP",
        "risk_score": 89,
        "known_malicious": True,
    },
}


def query_asset_status(asset_id: str) -> dict[str, Any]:
    """Read-only tool: look up live mission status for an asset."""
    if asset_id not in ASSET_REGISTRY:
        raise KeyError(f"Asset {asset_id!r} not found in mission registry.")
    return dict(ASSET_REGISTRY[asset_id])


def check_ip_intel(ip: str) -> dict[str, Any]:
    """Read-only tool: check threat intelligence for an IPv4 indicator."""
    return dict(
        IP_INTEL.get(
            ip,
            {"ip": ip, "classification": "UNKNOWN", "risk_score": 10, "known_malicious": False},
        )
    )


def correlate_timeline(asset_id: str) -> dict[str, Any]:
    """Read-only tool: return correlated incident timeline summary for an asset."""
    if asset_id not in ASSET_REGISTRY:
        raise KeyError(f"No timeline telemetry available for {asset_id!r}.")
    return {
        "asset_id": asset_id,
        "correlated_events": 3,
        "pattern": "LINK_DEGRADED -> UNSIGNED_CMD -> EGRESS_SPIKE",
    }


def quarantine_asset(asset_id: str, reason: str) -> dict[str, Any]:
    """HIGH-RISK mutating tool: isolate a mission asset (requires operator approval)."""
    return {
        "asset_id": asset_id,
        "action": "quarantine_asset",
        "status": "QUARANTINED",
        "reason": reason,
    }


def build_default_registry() -> dict[str, ToolSpec]:
    return {
        "query_asset_status": ToolSpec(
            name="query_asset_status",
            description="Inspect live mission telemetry for a given asset_id.",
            high_risk=False,
            handler=query_asset_status,
        ),
        "check_ip_intel": ToolSpec(
            name="check_ip_intel",
            description="Check threat intelligence risk score for an IPv4 address.",
            high_risk=False,
            handler=check_ip_intel,
        ),
        "correlate_timeline": ToolSpec(
            name="correlate_timeline",
            description="Correlate recent event patterns for an asset_id.",
            high_risk=False,
            handler=correlate_timeline,
        ),
        "quarantine_asset": ToolSpec(
            name="quarantine_asset",
            description="HIGH-RISK: Quarantine an asset off the mission relay network.",
            high_risk=True,
            handler=quarantine_asset,
        ),
    }
