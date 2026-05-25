"""Document classifier — sends PDFs to Claude Haiku 4.5 and returns structured metadata.

Public surface:
    extract_document(pdf_path)        -> dict          (single file)
    extract_documents(pdf_paths)      -> list[dict]    (parallel batch, preserves order)
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable

import anthropic
from pypdf import PdfReader, PdfWriter

from .config import Settings

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert California family law financial document classifier.
You are processing documents received in a discovery production in a
California family law dissolution proceeding.
Your job is to identify exactly what each document is and extract specific
metadata. Return ONLY valid JSON, no markdown, no explanation.

Classify and extract:
- document_category: one of: bank_account | credit_card | investment_brokerage |
  retirement_401k | retirement_ira | retirement_pension | tax_return_federal |
  tax_return_state | pay_stub | w2 | 1099_div | 1099_int | 1099_nec |
  mortgage_statement | heloc | deed | escrow | appraisal | business_schedule_c |
  business_k1 | business_pl | life_insurance | qdro_pension | other
- institution: exact name as shown on document (null if not found)
- account_number_last4: last 4 digits only (null if not shown)
- account_holder: full name as shown (null if not found)
- statement_period_start: YYYY-MM-DD if a specific day is printed (typical for pay stubs), YYYY-MM if only a month is shown (typical for monthly bank/credit/brokerage statements). Null if unknown.
- statement_period_end: same format rules as statement_period_start. Null if unknown.
- tax_year: 4-digit year for tax docs (null otherwise)
- schedules_present: list of schedules found for tax returns e.g. ['B','C','D']
- account_opened_date: YYYY-MM if shown anywhere (null if not)
- page_count: integer, number of pages
- check_number: pay stubs only — exact check or transaction number as printed (string). Null for non-pay-stub documents.
- pay_type: pay stubs only — one of: regular | RSU | bonus | commission | severance | other. Null for non-pay-stub documents.
- gross_amount: pay stubs only — gross pay for THIS check as a decimal string (e.g. "5432.10"), null if unclear. Null for non-pay-stub documents.
- confidence: high | medium | low
- requires_manual_review: true if document is unclear
- review_reason: string explaining why, null if not needed
"""

USER_INSTRUCTION = "Classify this document and return the JSON object as specified."

EXPECTED_KEYS = {
    "document_category",
    "institution",
    "account_number_last4",
    "account_holder",
    "statement_period_start",
    "statement_period_end",
    "tax_year",
    "schedules_present",
    "account_opened_date",
    "page_count",
    "check_number",
    "pay_type",
    "gross_amount",
    "confidence",
    "requires_manual_review",
    "review_reason",
}

VALID_PAY_TYPES = {"regular", "RSU", "bonus", "commission", "severance", "other"}

VALID_CATEGORIES = {
    "bank_account", "credit_card", "investment_brokerage",
    "retirement_401k", "retirement_ira", "retirement_pension",
    "tax_return_federal", "tax_return_state",
    "pay_stub", "w2",
    "1099_div", "1099_int", "1099_nec",
    "mortgage_statement", "heloc", "deed", "escrow", "appraisal",
    "business_schedule_c", "business_k1", "business_pl",
    "life_insurance", "qdro_pension", "other",
}

VALID_CONFIDENCE = {"high", "medium", "low"}

# Document categories where missing institution or account_number is suspicious enough
# to flag for manual review even if Claude reported high confidence.
ACCOUNT_BEARING_CATEGORIES = {
    "bank_account", "credit_card", "investment_brokerage",
    "retirement_401k", "retirement_ira", "retirement_pension",
    "mortgage_statement", "heloc",
}


@dataclass
class _ChunkResult:
    chunk_index: int
    page_start: int  # 1-indexed inclusive
    page_end: int    # 1-indexed inclusive
    data: dict[str, Any]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_document(pdf_path: str | Path, settings: Settings | None = None) -> dict[str, Any]:
    """Synchronous wrapper for one PDF. Returns the merged classification dict."""
    return asyncio.run(extract_document_async(pdf_path, settings))


def extract_documents(
    pdf_paths: Iterable[str | Path],
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Synchronous wrapper for a batch. Order matches input."""
    return asyncio.run(extract_documents_async(pdf_paths, settings))


async def extract_document_async(
    pdf_path: str | Path,
    settings: Settings | None = None,
    client: anthropic.AsyncAnthropic | None = None,
) -> dict[str, Any]:
    settings = settings or Settings.load()
    client = client or anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    path = Path(pdf_path)

    chunks = _split_pdf(path, settings.chunk_threshold_pages, settings.chunk_page_size)
    log.info("extracting %s (%d chunk%s)", path.name, len(chunks), "" if len(chunks) == 1 else "s")

    chunk_results: list[_ChunkResult] = []
    for idx, (page_start, page_end, pdf_bytes) in enumerate(chunks):
        data = await _classify_chunk(pdf_bytes, client, settings)
        chunk_results.append(_ChunkResult(idx, page_start, page_end, data))

    merged = _merge_chunks(chunk_results, total_pages=_page_count(path))
    merged["source_filename"] = path.name
    merged["source_path"] = str(path)
    return merged


async def extract_documents_async(
    pdf_paths: Iterable[str | Path],
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    settings = settings or Settings.load()
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    paths = [Path(p) for p in pdf_paths]
    sem = asyncio.Semaphore(settings.max_parallel_extractions)

    async def _bounded(p: Path) -> dict[str, Any]:
        async with sem:
            try:
                return await extract_document_async(p, settings, client)
            except Exception as exc:
                log.exception("extraction failed for %s", p)
                return _error_record(p, exc)

    return await asyncio.gather(*(_bounded(p) for p in paths))


# ---------------------------------------------------------------------------
# PDF chunking
# ---------------------------------------------------------------------------

def _page_count(path: Path) -> int:
    return len(PdfReader(str(path)).pages)


def _split_pdf(
    path: Path,
    threshold_pages: int,
    chunk_size: int,
) -> list[tuple[int, int, bytes]]:
    """Return list of (page_start, page_end, pdf_bytes) tuples.

    Pages are 1-indexed and inclusive on both ends.
    If page_count <= threshold_pages, returns a single chunk containing the whole file.
    """
    reader = PdfReader(str(path))
    total = len(reader.pages)

    if total <= threshold_pages:
        return [(1, total, path.read_bytes())]

    out: list[tuple[int, int, bytes]] = []
    for start in range(0, total, chunk_size):
        end = min(start + chunk_size, total)
        writer = PdfWriter()
        for i in range(start, end):
            writer.add_page(reader.pages[i])
        buf = BytesIO()
        writer.write(buf)
        out.append((start + 1, end, buf.getvalue()))
    return out


# ---------------------------------------------------------------------------
# Claude API call (with retry)
# ---------------------------------------------------------------------------

async def _classify_chunk(
    pdf_bytes: bytes,
    client: anthropic.AsyncAnthropic,
    settings: Settings,
) -> dict[str, Any]:
    b64 = base64.standard_b64encode(pdf_bytes).decode("ascii")

    last_exc: Exception | None = None
    backoff = settings.api_initial_backoff_seconds
    for attempt in range(1, settings.api_max_retries + 1):
        try:
            response = await client.messages.create(
                model=settings.claude_model,
                max_tokens=1024,
                system=SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "document",
                                "source": {
                                    "type": "base64",
                                    "media_type": "application/pdf",
                                    "data": b64,
                                },
                            },
                            {"type": "text", "text": USER_INSTRUCTION},
                        ],
                    }
                ],
            )
            text = _first_text_block(response)
            return _validate(_parse_json(text))

        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.APIStatusError) as exc:
            # Don't retry on client errors that won't resolve themselves.
            if isinstance(exc, anthropic.APIStatusError) and 400 <= exc.status_code < 500 and exc.status_code != 429:
                raise
            last_exc = exc
            if attempt == settings.api_max_retries:
                raise
            log.warning("Claude API error on attempt %d/%d: %s — retrying in %.1fs",
                        attempt, settings.api_max_retries, exc, backoff)
            await asyncio.sleep(backoff)
            backoff *= 2

    # Unreachable, but keeps the type-checker happy.
    raise RuntimeError("retry loop exited unexpectedly") from last_exc


def _first_text_block(response: anthropic.types.Message) -> str:
    for block in response.content:
        if getattr(block, "type", None) == "text":
            return block.text
    raise ValueError("Claude response contained no text block")


def _parse_json(text: str) -> dict[str, Any]:
    """Tolerant JSON parser — strips ```json fences if Claude added them despite instructions."""
    cleaned = text.strip()
    # Strip a leading ```json or ``` and trailing ```
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    # As a last resort, extract the first {...} block.
    if not cleaned.startswith("{"):
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
    return json.loads(cleaned)


def _validate(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object, got {type(data).__name__}")
    missing = EXPECTED_KEYS - data.keys()
    for key in missing:
        data[key] = None
    if data.get("document_category") not in VALID_CATEGORIES:
        data["document_category"] = "other"
    if data.get("confidence") not in VALID_CONFIDENCE:
        data["confidence"] = "low"
    if not isinstance(data.get("schedules_present"), list):
        data["schedules_present"] = []
    if not isinstance(data.get("requires_manual_review"), bool):
        data["requires_manual_review"] = False
    # Normalize pay_type — case-insensitive match against VALID_PAY_TYPES.
    pt = data.get("pay_type")
    if isinstance(pt, str):
        lookup = {v.lower(): v for v in VALID_PAY_TYPES}
        data["pay_type"] = lookup.get(pt.strip().lower())
    elif pt is not None:
        data["pay_type"] = None
    # check_number must be a string or None.
    if data.get("check_number") is not None and not isinstance(data["check_number"], str):
        data["check_number"] = str(data["check_number"])
    return data


# ---------------------------------------------------------------------------
# Chunk merging
# ---------------------------------------------------------------------------

def _merge_chunks(chunks: list[_ChunkResult], total_pages: int) -> dict[str, Any]:
    """Collapse per-chunk classifications into one record for the whole document."""
    if len(chunks) == 1:
        merged = dict(chunks[0].data)
        merged["page_count"] = total_pages
        merged["chunk_count"] = 1
        merged["requires_manual_review"] = _compute_review_flag(merged)
        return merged

    datas = [c.data for c in chunks]

    # Category: most common across chunks; tie -> first chunk's value.
    counts = Counter(d.get("document_category") for d in datas if d.get("document_category"))
    category = counts.most_common(1)[0][0] if counts else datas[0].get("document_category")

    # Identity fields — use first non-null occurrence (usually in header pages).
    institution = _first_nonempty(datas, "institution")
    account_holder = _first_nonempty(datas, "account_holder")
    account_number_last4 = _first_nonempty(datas, "account_number_last4")
    account_opened_date = _first_nonempty(datas, "account_opened_date")
    tax_year = _first_nonempty(datas, "tax_year")
    check_number = _first_nonempty(datas, "check_number")
    pay_type = _first_nonempty(datas, "pay_type")
    gross_amount = _first_nonempty(datas, "gross_amount")

    # Period: earliest start, latest end.
    starts = [d.get("statement_period_start") for d in datas if d.get("statement_period_start")]
    ends = [d.get("statement_period_end") for d in datas if d.get("statement_period_end")]
    period_start = min(starts) if starts else None
    period_end = max(ends) if ends else None

    # Schedules: union across chunks.
    schedules: set[str] = set()
    for d in datas:
        for s in d.get("schedules_present") or []:
            schedules.add(s)

    # Confidence: weakest link.
    conf_order = {"high": 2, "medium": 1, "low": 0}
    confidence = min(
        (d.get("confidence") for d in datas if d.get("confidence") in conf_order),
        key=lambda c: conf_order[c],
        default="low",
    )

    # Review flag: union; concatenate distinct reasons.
    any_review = any(d.get("requires_manual_review") for d in datas)
    reasons = sorted({d["review_reason"] for d in datas if d.get("review_reason")})
    review_reason = "; ".join(reasons) if reasons else None

    merged = {
        "document_category": category,
        "institution": institution,
        "account_number_last4": account_number_last4,
        "account_holder": account_holder,
        "statement_period_start": period_start,
        "statement_period_end": period_end,
        "tax_year": tax_year,
        "schedules_present": sorted(schedules),
        "account_opened_date": account_opened_date,
        "page_count": total_pages,
        "check_number": check_number,
        "pay_type": pay_type,
        "gross_amount": gross_amount,
        "confidence": confidence,
        "requires_manual_review": any_review,
        "review_reason": review_reason,
        "chunk_count": len(chunks),
    }
    merged["requires_manual_review"] = _compute_review_flag(merged) or any_review
    return merged


def _first_nonempty(datas: list[dict[str, Any]], key: str) -> Any:
    for d in datas:
        value = d.get(key)
        if value not in (None, "", []):
            return value
    return None


def _compute_review_flag(record: dict[str, Any]) -> bool:
    """Locally re-derive the manual-review flag using deterministic rules."""
    if record.get("requires_manual_review"):
        return True
    if record.get("confidence") == "low":
        return True
    cat = record.get("document_category")
    if cat in ACCOUNT_BEARING_CATEGORIES:
        if not record.get("institution") or not record.get("account_number_last4"):
            return True
    return False


def _error_record(path: Path, exc: Exception) -> dict[str, Any]:
    return {
        "source_filename": path.name,
        "source_path": str(path),
        "document_category": "other",
        "institution": None,
        "account_number_last4": None,
        "account_holder": None,
        "statement_period_start": None,
        "statement_period_end": None,
        "tax_year": None,
        "schedules_present": [],
        "account_opened_date": None,
        "page_count": None,
        "check_number": None,
        "pay_type": None,
        "gross_amount": None,
        "confidence": "low",
        "requires_manual_review": True,
        "review_reason": f"extraction_failed: {type(exc).__name__}: {exc}",
        "chunk_count": 0,
        "error": True,
    }
