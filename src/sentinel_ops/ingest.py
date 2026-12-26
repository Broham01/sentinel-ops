"""Messy unstructured data ingestion (PDFs & noisy telemetry logs -> strict JSON).

Strips corrupted/noise lines, extracts structured mission entities (asset IDs,
IPv4 addresses, ISO timestamps, severities), and preserves exact page/line lineage.
"""

import io
import re
from pathlib import Path

from pypdf import PdfReader

from sentinel_ops.schemas import EvidenceBlock, IngestedDocument, Severity

_TIMESTAMP_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\b")
_SEVERITY_RE = re.compile(r"\b(CRITICAL|HIGH|WARN|INFO)\b")
_ASSET_RE = re.compile(r"\b(?:UAV|ENCLAVE-GW|SAT|NODE)-\d{2,4}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

_SEVERITY_RANK: dict[Severity, int] = {"INFO": 0, "WARN": 1, "HIGH": 2, "CRITICAL": 3}


def _extract_block(source_name: str, location: str, raw_text: str) -> EvidenceBlock | None:
    cleaned = " ".join(raw_text.split()).strip()
    if not cleaned:
        return None

    ts_match = _TIMESTAMP_RE.search(cleaned)
    sev_match = _SEVERITY_RE.search(cleaned)
    assets = sorted(set(_ASSET_RE.findall(cleaned)))
    ips = sorted(set(_IPV4_RE.findall(cleaned)))

    # Drop obvious telemetry garbage that contains no signal or structured markers
    if not (ts_match or sev_match or assets or ips) and (
        cleaned.startswith("---") or "noise_frame" in cleaned.lower()
    ):
        return None

    severity: Severity | None = sev_match.group(1) if sev_match else None  # type: ignore[assignment]
    return EvidenceBlock(
        source_name=source_name,
        location=location,
        severity=severity,
        timestamp=ts_match.group(0) if ts_match else None,
        asset_ids=assets,
        ip_addresses=ips,
        text=cleaned,
    )


def _summarize(
    source_name: str,
    source_type: str,
    total_raw: int,
    blocks: list[EvidenceBlock],
) -> IngestedDocument:
    unique_assets = sorted({a for b in blocks for a in b.asset_ids})
    unique_ips = sorted({ip for b in blocks for ip in b.ip_addresses})
    highest: Severity = "INFO"
    for b in blocks:
        if b.severity and _SEVERITY_RANK[b.severity] > _SEVERITY_RANK[highest]:
            highest = b.severity

    return IngestedDocument(
        source_name=source_name,
        source_type=source_type,  # type: ignore[arg-type]
        total_raw_units=total_raw,
        dropped_noise_units=max(0, total_raw - len(blocks)),
        blocks=blocks,
        unique_assets=unique_assets,
        unique_ips=unique_ips,
        highest_severity=highest,
    )


def ingest_log_text(source_name: str, content: str) -> IngestedDocument:
    """Parse noisy raw telemetry/incident log lines into structured EvidenceBlocks."""
    raw_lines = content.splitlines()
    blocks: list[EvidenceBlock] = []
    for idx, line in enumerate(raw_lines, start=1):
        block = _extract_block(source_name, f"line:{idx}", line)
        if block is not None:
            blocks.append(block)
    return _summarize(source_name, "log", len(raw_lines), blocks)


def ingest_pdf_bytes(source_name: str, pdf_bytes: bytes) -> IngestedDocument:
    """Parse a multi-page PDF into structured EvidenceBlocks with exact page lineage."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    blocks: list[EvidenceBlock] = []
    for page_num, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        block = _extract_block(source_name, f"page:{page_num}", text)
        if block is not None:
            blocks.append(block)
    return _summarize(source_name, "pdf", len(reader.pages), blocks)


def ingest_file(path: Path) -> IngestedDocument:
    """Auto-detect PDF vs. raw log file and return a validated IngestedDocument."""
    if path.suffix.lower() == ".pdf":
        return ingest_pdf_bytes(path.name, path.read_bytes())
    return ingest_log_text(path.name, path.read_text(encoding="utf-8", errors="replace"))
