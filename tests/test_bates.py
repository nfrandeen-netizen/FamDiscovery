"""Tests for backend.bates."""
from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from backend import bates


def _make_pdf(num_pages: int, dest: Path) -> Path:
    w = PdfWriter()
    for _ in range(num_pages):
        w.add_blank_page(width=612, height=792)
    with dest.open("wb") as f:
        w.write(f)
    return dest


def _doc(
    *,
    name: str,
    category: str,
    pages: int,
    period_start: str | None = None,
    period_end: str | None = None,
    tax_year: int | None = None,
    institution: str | None = None,
    last4: str | None = None,
) -> dict:
    return {
        "source_filename": name,
        "document_category": category,
        "page_count": pages,
        "statement_period_start": period_start,
        "statement_period_end": period_end,
        "tax_year": tax_year,
        "institution": institution,
        "account_number_last4": last4,
    }


class TestAssignBates:
    def test_simple_sequential_assignment(self):
        docs = [
            _doc(name="a.pdf", category="bank_account", pages=3, period_start="2024-01"),
            _doc(name="b.pdf", category="bank_account", pages=2, period_start="2024-02"),
        ]
        out = bates.assign_bates(docs, prefix="SMITH")
        assert out[0]["bates_start"] == "SMITH00001"
        assert out[0]["bates_end"] == "SMITH00003"
        assert out[1]["bates_start"] == "SMITH00004"
        assert out[1]["bates_end"] == "SMITH00005"

    def test_custom_start_number(self):
        docs = [_doc(name="x.pdf", category="bank_account", pages=2, period_start="2024-01")]
        out = bates.assign_bates(docs, prefix="JONES", start=100)
        assert out[0]["bates_start"] == "JONES00100"
        assert out[0]["bates_end"] == "JONES00101"

    def test_category_sort_order_tax_before_paystub(self):
        docs = [
            _doc(name="paystub.pdf", category="pay_stub", pages=1, period_start="2024-01-15"),
            _doc(name="tax.pdf", category="tax_return_federal", pages=8, tax_year=2024),
        ]
        out = bates.assign_bates(docs, prefix="A")
        assert out[0]["source_filename"] == "tax.pdf"
        assert out[1]["source_filename"] == "paystub.pdf"

    def test_within_category_period_ascending(self):
        docs = [
            _doc(name="march.pdf", category="bank_account", pages=1, period_start="2024-03"),
            _doc(name="jan.pdf", category="bank_account", pages=1, period_start="2024-01"),
            _doc(name="feb.pdf", category="bank_account", pages=1, period_start="2024-02"),
        ]
        out = bates.assign_bates(docs, prefix="A")
        assert [d["source_filename"] for d in out] == ["jan.pdf", "feb.pdf", "march.pdf"]

    def test_unknown_category_sorted_last(self):
        docs = [
            _doc(name="other.pdf", category="other", pages=1),
            _doc(name="bank.pdf", category="bank_account", pages=1, period_start="2024-01"),
        ]
        out = bates.assign_bates(docs, prefix="A")
        assert out[0]["source_filename"] == "bank.pdf"
        assert out[1]["source_filename"] == "other.pdf"

    def test_zero_or_missing_page_count_treated_as_one(self):
        docs = [
            _doc(name="zero.pdf", category="bank_account", pages=0, period_start="2024-01"),
            _doc(name="none.pdf", category="bank_account", pages=None, period_start="2024-02"),  # type: ignore[arg-type]
        ]
        out = bates.assign_bates(docs, prefix="A")
        assert out[0]["bates_start"] == out[0]["bates_end"] == "A00001"
        assert out[1]["bates_start"] == out[1]["bates_end"] == "A00002"

    def test_invalid_prefix_rejected(self):
        with pytest.raises(ValueError):
            bates.assign_bates([], prefix="")
        with pytest.raises(ValueError):
            bates.assign_bates([], prefix="HAS SPACE")
        with pytest.raises(ValueError):
            bates.assign_bates([], prefix="HAS-DASH")

    def test_five_digit_padding(self):
        docs = [_doc(name="big.pdf", category="bank_account", pages=99999, period_start="2024-01")]
        out = bates.assign_bates(docs, prefix="X")
        assert out[0]["bates_start"] == "X00001"
        assert out[0]["bates_end"] == "X99999"


def _page_content_bytes(reader: PdfReader, page_idx: int) -> bytes:
    content_obj = reader.pages[page_idx]["/Contents"]
    streams = content_obj if hasattr(content_obj, "__iter__") and not hasattr(content_obj, "get_data") else [content_obj]
    joined = b""
    for s in streams:
        try:
            joined += s.get_data()
        except AttributeError:
            joined += s.get_object().get_data()
    return joined


class TestStampPdf:
    def test_stamp_preserves_page_count(self, tmp_path):
        src = _make_pdf(3, tmp_path / "in.pdf")
        dest = tmp_path / "out.pdf"
        labels = bates.stamp_pdf(src, dest, prefix="ACME", start_num=1)
        assert dest.exists()
        assert len(labels) == 3
        reader = PdfReader(str(dest))
        assert len(reader.pages) == 3

    def test_every_page_gets_unique_sequential_label(self, tmp_path):
        src = _make_pdf(4, tmp_path / "in.pdf")
        dest = tmp_path / "out.pdf"
        labels = bates.stamp_pdf(src, dest, prefix="X", start_num=10)
        assert labels == ["X00010", "X00011", "X00012", "X00013"]

        reader = PdfReader(str(dest))
        for i, expected in enumerate(labels):
            content = _page_content_bytes(reader, i)
            assert expected.encode() in content or f"({expected})".encode() in content, \
                f"page {i+1} missing label {expected}"

    def test_starting_at_higher_number(self, tmp_path):
        src = _make_pdf(2, tmp_path / "in.pdf")
        labels = bates.stamp_pdf(src, tmp_path / "out.pdf", prefix="SA", start_num=42)
        assert labels == ["SA00042", "SA00043"]

    def test_pages_dont_get_each_others_labels(self, tmp_path):
        """Page N must only contain label N, never N-1 or N+1."""
        src = _make_pdf(3, tmp_path / "in.pdf")
        bates.stamp_pdf(src, tmp_path / "out.pdf", prefix="Z", start_num=1)
        reader = PdfReader(str(tmp_path / "out.pdf"))
        p0 = _page_content_bytes(reader, 0)
        p1 = _page_content_bytes(reader, 1)
        p2 = _page_content_bytes(reader, 2)
        assert b"Z00001" in p0 and b"Z00002" not in p0 and b"Z00003" not in p0
        assert b"Z00002" in p1 and b"Z00001" not in p1 and b"Z00003" not in p1
        assert b"Z00003" in p2 and b"Z00001" not in p2 and b"Z00002" not in p2

    def test_stamp_creates_dest_directory(self, tmp_path):
        src = _make_pdf(1, tmp_path / "in.pdf")
        dest = tmp_path / "nested" / "deeper" / "out.pdf"
        bates.stamp_pdf(src, dest, prefix="X", start_num=1)
        assert dest.exists()

    def test_empty_pdf_rejected(self, tmp_path):
        src = tmp_path / "empty.pdf"
        w = PdfWriter()
        with src.open("wb") as f:
            w.write(f)
        with pytest.raises((ValueError, Exception)):
            bates.stamp_pdf(src, tmp_path / "out.pdf", prefix="X", start_num=1)


class TestStampAll:
    def test_stamps_every_doc(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        dest_dir = tmp_path / "dest"

        docs = [
            _doc(name="a.pdf", category="bank_account", pages=2, period_start="2024-01"),
            _doc(name="b.pdf", category="bank_account", pages=1, period_start="2024-02"),
        ]
        _make_pdf(2, src_dir / "a.pdf")
        _make_pdf(1, src_dir / "b.pdf")
        bates.assign_bates(docs, prefix="X")
        bates.stamp_all(docs, src_dir, dest_dir)

        assert (dest_dir / "a.pdf").exists()
        assert (dest_dir / "b.pdf").exists()
        # Page counts preserved
        assert len(PdfReader(str(dest_dir / "a.pdf")).pages) == 2
        assert len(PdfReader(str(dest_dir / "b.pdf")).pages) == 1
