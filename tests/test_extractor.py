"""Tests for backend.extractor.

Two flavors:
  * Unit tests run with no API key and no network — they validate parsing,
    chunk-splitting, and merge logic against synthetic data.
  * The integration test scans samples/ for real PDFs and hits the live
    Claude API. It is skipped automatically if ANTHROPIC_API_KEY is unset
    or samples/ is empty.
"""
from __future__ import annotations

import asyncio
import json
import os
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pypdf import PdfWriter

from backend import extractor
from backend.extractor import (
    EXPECTED_KEYS,
    VALID_CATEGORIES,
    VALID_CONFIDENCE,
    _ChunkResult,
    _merge_chunks,
    _parse_json,
    _split_pdf,
    _validate,
)

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pdf(num_pages: int, dest: Path) -> Path:
    """Generate a minimal multi-page PDF for chunking tests."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)  # US Letter
    with dest.open("wb") as fh:
        writer.write(fh)
    return dest


def _fake_message(text: str):
    """Build a fake anthropic.types.Message-shaped object."""
    block = MagicMock()
    block.type = "text"
    block.text = text
    msg = MagicMock()
    msg.content = [block]
    return msg


def _good_payload(**overrides) -> dict:
    base = {
        "document_category": "bank_account",
        "institution": "Bank of America",
        "account_number_last4": "4821",
        "account_holder": "Jane Doe",
        "statement_period_start": "2022-01",
        "statement_period_end": "2022-12",
        "tax_year": None,
        "schedules_present": [],
        "account_opened_date": None,
        "page_count": 12,
        "confidence": "high",
        "requires_manual_review": False,
        "review_reason": None,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# JSON parsing
# ---------------------------------------------------------------------------

class TestParseJson:
    def test_plain_json(self):
        out = _parse_json('{"document_category": "bank_account", "confidence": "high"}')
        assert out["document_category"] == "bank_account"

    def test_strips_markdown_fence(self):
        wrapped = '```json\n{"document_category": "pay_stub", "confidence": "medium"}\n```'
        out = _parse_json(wrapped)
        assert out["document_category"] == "pay_stub"

    def test_strips_bare_fence(self):
        wrapped = '```\n{"confidence": "low"}\n```'
        assert _parse_json(wrapped)["confidence"] == "low"

    def test_extracts_object_from_chatter(self):
        wrapped = 'Here you go:\n{"document_category": "w2", "confidence": "high"}\nThanks!'
        assert _parse_json(wrapped)["document_category"] == "w2"

    def test_invalid_json_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _parse_json("not valid")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class TestValidate:
    def test_passes_complete_record(self):
        out = _validate(_good_payload())
        assert set(out.keys()) >= EXPECTED_KEYS

    def test_fills_missing_keys_with_none(self):
        out = _validate({"document_category": "pay_stub", "confidence": "high"})
        for key in EXPECTED_KEYS:
            assert key in out

    def test_unknown_category_coerced_to_other(self):
        out = _validate(_good_payload(document_category="moon_rocks"))
        assert out["document_category"] == "other"

    def test_unknown_confidence_coerced_to_low(self):
        out = _validate(_good_payload(confidence="kinda"))
        assert out["confidence"] == "low"

    def test_schedules_normalized_to_list(self):
        out = _validate(_good_payload(schedules_present="B,C,D"))
        assert out["schedules_present"] == []

    def test_review_flag_normalized_to_bool(self):
        out = _validate(_good_payload(requires_manual_review="yes"))
        assert out["requires_manual_review"] is False

    def test_non_dict_raises(self):
        with pytest.raises(ValueError):
            _validate(["a list"])  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# PDF chunking
# ---------------------------------------------------------------------------

class TestSplitPdf:
    def test_small_pdf_returns_one_chunk(self, tmp_path):
        pdf = _make_pdf(10, tmp_path / "small.pdf")
        chunks = _split_pdf(pdf, threshold_pages=100, chunk_size=50)
        assert len(chunks) == 1
        assert chunks[0][0:2] == (1, 10)

    def test_threshold_boundary_no_split(self, tmp_path):
        pdf = _make_pdf(100, tmp_path / "edge.pdf")
        chunks = _split_pdf(pdf, threshold_pages=100, chunk_size=50)
        assert len(chunks) == 1

    def test_large_pdf_splits_into_50_page_chunks(self, tmp_path):
        pdf = _make_pdf(140, tmp_path / "large.pdf")
        chunks = _split_pdf(pdf, threshold_pages=100, chunk_size=50)
        assert len(chunks) == 3
        assert chunks[0][0:2] == (1, 50)
        assert chunks[1][0:2] == (51, 100)
        assert chunks[2][0:2] == (101, 140)

    def test_chunks_are_valid_pdfs(self, tmp_path):
        from pypdf import PdfReader
        pdf = _make_pdf(120, tmp_path / "big.pdf")
        chunks = _split_pdf(pdf, threshold_pages=100, chunk_size=50)
        for _, _, blob in chunks:
            reader = PdfReader(BytesIO(blob))
            assert len(reader.pages) > 0


# ---------------------------------------------------------------------------
# Chunk merging
# ---------------------------------------------------------------------------

class TestMergeChunks:
    def test_single_chunk_passes_through(self):
        cr = _ChunkResult(0, 1, 12, _good_payload())
        out = _merge_chunks([cr], total_pages=12)
        assert out["document_category"] == "bank_account"
        assert out["page_count"] == 12
        assert out["chunk_count"] == 1

    def test_period_widens_across_chunks(self):
        a = _ChunkResult(0, 1, 50, _good_payload(
            statement_period_start="2022-01", statement_period_end="2022-04"))
        b = _ChunkResult(1, 51, 100, _good_payload(
            statement_period_start="2022-05", statement_period_end="2022-08"))
        c = _ChunkResult(2, 101, 140, _good_payload(
            statement_period_start="2022-09", statement_period_end="2022-12"))
        merged = _merge_chunks([a, b, c], total_pages=140)
        assert merged["statement_period_start"] == "2022-01"
        assert merged["statement_period_end"] == "2022-12"
        assert merged["page_count"] == 140
        assert merged["chunk_count"] == 3

    def test_first_nonempty_institution_wins(self):
        a = _ChunkResult(0, 1, 50, _good_payload(institution=None, account_number_last4=None))
        b = _ChunkResult(1, 51, 100, _good_payload(institution="Chase", account_number_last4="9911"))
        merged = _merge_chunks([a, b], total_pages=100)
        assert merged["institution"] == "Chase"
        assert merged["account_number_last4"] == "9911"

    def test_schedules_are_unioned(self):
        a = _ChunkResult(0, 1, 50, _good_payload(
            document_category="tax_return_federal", schedules_present=["B", "C"]))
        b = _ChunkResult(1, 51, 100, _good_payload(
            document_category="tax_return_federal", schedules_present=["C", "D"]))
        merged = _merge_chunks([a, b], total_pages=100)
        assert merged["schedules_present"] == ["B", "C", "D"]

    def test_confidence_takes_weakest(self):
        a = _ChunkResult(0, 1, 50, _good_payload(confidence="high"))
        b = _ChunkResult(1, 51, 100, _good_payload(confidence="low"))
        merged = _merge_chunks([a, b], total_pages=100)
        assert merged["confidence"] == "low"

    def test_review_flagged_when_account_doc_missing_institution(self):
        cr = _ChunkResult(0, 1, 10, _good_payload(
            document_category="bank_account", institution=None,
            confidence="high", requires_manual_review=False))
        merged = _merge_chunks([cr], total_pages=10)
        assert merged["requires_manual_review"] is True

    def test_review_flagged_when_low_confidence(self):
        cr = _ChunkResult(0, 1, 10, _good_payload(confidence="low"))
        merged = _merge_chunks([cr], total_pages=10)
        assert merged["requires_manual_review"] is True


# ---------------------------------------------------------------------------
# Parallel batch — mock the API
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_parallel_extraction_with_10_files(tmp_path, monkeypatch):
    """Ensure asyncio.gather + semaphore handles 10 docs concurrently."""
    # Create 10 fake PDFs
    paths = [_make_pdf(3, tmp_path / f"doc{i}.pdf") for i in range(10)]

    # Avoid loading real settings (no API key needed for this test).
    from backend.config import Settings
    fake_settings = Settings(
        anthropic_api_key="sk-test",
        claude_model="claude-haiku-4-5-20251001",
        max_parallel_extractions=5,
        chunk_page_size=50,
        chunk_threshold_pages=100,
        api_max_retries=3,
        api_initial_backoff_seconds=0.01,
        samples_dir=tmp_path,
    )

    call_count = {"n": 0}

    async def fake_create(**kwargs):
        call_count["n"] += 1
        await asyncio.sleep(0.01)
        return _fake_message(json.dumps(_good_payload(institution=f"Bank {call_count['n']}")))

    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=fake_create)

    with patch("backend.extractor.anthropic.AsyncAnthropic", return_value=fake_client):
        results = await extractor.extract_documents_async(paths, fake_settings)

    assert len(results) == 10
    assert call_count["n"] == 10
    for r in results:
        assert r["document_category"] in VALID_CATEGORIES
        assert r["confidence"] in VALID_CONFIDENCE
        assert r["source_filename"].endswith(".pdf")


# ---------------------------------------------------------------------------
# Retry logic
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_retries_on_rate_limit_then_succeeds(tmp_path):
    import anthropic as anthro_mod

    pdf = _make_pdf(2, tmp_path / "retry.pdf")

    from backend.config import Settings
    settings = Settings(
        anthropic_api_key="sk-test",
        claude_model="claude-haiku-4-5-20251001",
        max_parallel_extractions=1,
        chunk_page_size=50,
        chunk_threshold_pages=100,
        api_max_retries=3,
        api_initial_backoff_seconds=0.001,
        samples_dir=tmp_path,
    )

    attempts = {"n": 0}

    async def flaky(**kwargs):
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise anthro_mod.APIConnectionError(request=MagicMock())
        return _fake_message(json.dumps(_good_payload()))

    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=flaky)

    result = await extractor.extract_document_async(pdf, settings, client=fake_client)
    assert attempts["n"] == 2
    assert result["document_category"] == "bank_account"


# ---------------------------------------------------------------------------
# Live integration test — only runs if a samples PDF and API key are present.
# ---------------------------------------------------------------------------

def _sample_pdfs() -> list[Path]:
    if not SAMPLES_DIR.exists():
        return []
    return sorted(SAMPLES_DIR.glob("*.pdf"))


@pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY not set",
)
@pytest.mark.skipif(
    not _sample_pdfs(),
    reason="No PDFs in samples/ — drop test files in to run live extraction",
)
def test_live_extraction_against_samples(capsys):
    """Run the real extractor on every PDF in samples/ and assert the shape."""
    paths = _sample_pdfs()
    results = extractor.extract_documents(paths)
    assert len(results) == len(paths)

    print("\n\n========== LIVE EXTRACTION RESULTS ==========")
    for r in results:
        print(f"\n--- {r['source_filename']} ---")
        printable = {k: v for k, v in r.items() if k != "source_path"}
        print(json.dumps(printable, indent=2, default=str))
    print("=============================================\n")

    for r in results:
        assert r["source_filename"]
        assert r["document_category"] in VALID_CATEGORIES
        assert r["confidence"] in VALID_CONFIDENCE
        assert isinstance(r["requires_manual_review"], bool)
        assert isinstance(r["schedules_present"], list)
