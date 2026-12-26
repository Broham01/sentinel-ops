"""Strict Pydantic v2 schemas for messy ingestion with exact source lineage."""

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["INFO", "WARN", "HIGH", "CRITICAL"]


class EvidenceBlock(BaseModel):
    source_name: str
    location: str = Field(description="Exact page (e.g. 'page:1') or line ('line:6') lineage")
    severity: Severity | None = None
    timestamp: str | None = None
    asset_ids: list[str] = Field(default_factory=list)
    ip_addresses: list[str] = Field(default_factory=list)
    text: str


class IngestedDocument(BaseModel):
    source_name: str
    source_type: Literal["pdf", "log"]
    total_raw_units: int = Field(ge=0)
    dropped_noise_units: int = Field(ge=0)
    blocks: list[EvidenceBlock] = Field(default_factory=list)
    unique_assets: list[str] = Field(default_factory=list)
    unique_ips: list[str] = Field(default_factory=list)
    highest_severity: Severity = "INFO"
