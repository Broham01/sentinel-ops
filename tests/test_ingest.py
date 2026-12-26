"""Unit tests for messy log and PDF ingestion with entity & lineage extraction."""

from pathlib import Path

from sentinel_ops.ingest import ingest_file, ingest_pdf_bytes


def _minimal_valid_pdf_bytes(text: str) -> bytes:
    """Build a tiny valid single-page PDF in memory with zero external fonts needed."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(buf)


def test_ingest_noisy_mission_log_strips_garbage_and_extracts_entities() -> None:
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "mission_incident_log.txt"
    doc = ingest_file(sample)

    assert doc.source_type == "log"
    assert doc.dropped_noise_units == 3
    assert doc.highest_severity == "CRITICAL"
    assert doc.unique_assets == ["ENCLAVE-GW-02", "UAV-07"]
    assert doc.unique_ips == ["198.51.100.77", "203.0.113.88"]
    critical = [b for b in doc.blocks if b.severity == "CRITICAL"]
    assert len(critical) == 1
    assert critical[0].location == "line:6"


def test_ingest_real_pdf_extracts_entities_with_page_lineage() -> None:
    pdf_bytes = _minimal_valid_pdf_bytes(
        "CRITICAL alert on UAV-07 from 198.51.100.77 relay ENCLAVE-GW-02"
    )
    doc = ingest_pdf_bytes("briefing.pdf", pdf_bytes)

    assert doc.source_type == "pdf"
    assert len(doc.blocks) == 1
    assert doc.blocks[0].location == "page:1"
    assert doc.highest_severity == "CRITICAL"
    assert doc.unique_assets == ["ENCLAVE-GW-02", "UAV-07"]
    assert doc.unique_ips == ["198.51.100.77"]
