"""Offline classifier used by the demo pipeline — no Anthropic API key required.

FamDiscovery's real classifier (`backend.extractor`) sends each PDF to Claude
Haiku 4.5. That is the product. This module is a stand-in used only for the
runnable demo: the synthetic document generator (`scripts.generate_test_docs`)
stamps a ground-truth classification into each PDF's metadata, and this module
reads it back. The record it returns is byte-for-byte in the same schema the
live extractor emits, so every downstream stage — Bates numbering, organizing,
gap detection, reporting — behaves identically whether classification came from
Claude or from embedded truth.

Real client PDFs never carry the embedded-truth key, so if this extractor is
pointed at one it returns a record flagged for manual review with a clear
reason, rather than silently guessing.

Public surface mirrors `backend.extractor`:
    extract_documents(pdf_paths) -> list[dict]   (order matches input)
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Iterable

from pypdf import PdfReader

from .extractor import _compute_review_flag, _validate

log = logging.getLogger(__name__)

# Must match scripts.generate_test_docs.TRUTH_METADATA_KEY. Kept as a local
# constant so the backend product package never imports the dev-only scripts.
TRUTH_METADATA_KEY = "/FamDiscoveryTruth"


def extract_documents(
    pdf_paths: Iterable[str | Path],
    settings: Any | None = None,  # accepted for signature parity with extractor
) -> list[dict[str, Any]]:
    """Classify each PDF by reading embedded ground truth. Order matches input."""
    return [extract_document(p) for p in pdf_paths]


def extract_document(pdf_path: str | Path) -> dict[str, Any]:
    path = Path(pdf_path)
    truth = _read_embedded_truth(path)
    if truth is None:
        log.warning("no embedded ground truth in %s — flagging for manual review", path.name)
        record = _no_truth_record(path)
    else:
        record = _validate(truth)
        record["chunk_count"] = 1
        record["requires_manual_review"] = _compute_review_flag(record)
    record["source_filename"] = path.name
    record["source_path"] = str(path)
    return record


def _read_embedded_truth(path: Path) -> dict[str, Any] | None:
    reader = PdfReader(str(path))
    metadata = reader.metadata or {}
    raw = metadata.get(TRUTH_METADATA_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        log.warning("embedded truth in %s is not valid JSON", path.name)
        return None
    if not isinstance(data, dict):
        return None
    # Trust the file for page_count if present; otherwise count pages directly.
    data.setdefault("page_count", len(reader.pages))
    return data


def _no_truth_record(path: Path) -> dict[str, Any]:
    record = _validate({
        "document_category": "other",
        "confidence": "low",
        "requires_manual_review": True,
        "review_reason": (
            "offline demo mode: no embedded ground truth found. This PDF was not "
            "produced by the synthetic generator; classify it with the live "
            "Claude extractor (backend.extractor)."
        ),
    })
    record["page_count"] = len(PdfReader(str(path)).pages)
    record["chunk_count"] = 0
    return record
