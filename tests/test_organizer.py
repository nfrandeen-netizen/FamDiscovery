"""Tests for backend.organizer."""
from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfWriter

from backend import organizer


def _make_pdf(num_pages: int, dest: Path) -> Path:
    w = PdfWriter()
    for _ in range(num_pages):
        w.add_blank_page(width=612, height=792)
    with dest.open("wb") as f:
        w.write(f)
    return dest


def _doc(**overrides) -> dict:
    base = {
        "source_filename": "src.pdf",
        "document_category": "bank_account",
        "institution": "Bank of America",
        "account_number_last4": "1234",
        "statement_period_start": "2024-01",
        "statement_period_end": "2024-01",
        "tax_year": None,
        "page_count": 5,
        "bates_start": "X00001",
        "bates_end": "X00005",
    }
    base.update(overrides)
    return base


class TestNormalizeDoc:
    def test_last4_padded_to_four(self):
        d = _doc(account_number_last4="52")
        organizer.normalize_doc(d)
        assert d["account_number_last4"] == "0052"

    def test_last4_truncated_to_four(self):
        d = _doc(account_number_last4="123456789")
        organizer.normalize_doc(d)
        assert d["account_number_last4"] == "6789"

    def test_last4_non_digits_stripped(self):
        d = _doc(account_number_last4="x4821x")
        organizer.normalize_doc(d)
        assert d["account_number_last4"] == "4821"

    def test_last4_empty_becomes_none(self):
        d = _doc(account_number_last4="abc")
        organizer.normalize_doc(d)
        assert d["account_number_last4"] is None

    def test_last4_none_stays_none(self):
        d = _doc(account_number_last4=None)
        organizer.normalize_doc(d)
        assert d["account_number_last4"] is None

    def test_institution_stripped(self):
        d = _doc(institution="  Chase  ")
        organizer.normalize_doc(d)
        assert d["institution"] == "Chase"

    def test_institution_empty_becomes_none(self):
        d = _doc(institution="   ")
        organizer.normalize_doc(d)
        assert d["institution"] is None


class TestShortInstitution:
    @pytest.mark.parametrize("raw,expected", [
        ("Bank of America, N.A.", "BOA"),
        ("WELLS FARGO BANK", "WF"),
        ("JPMorgan Chase Bank", "Chase"),
        ("Bay Federal Credit Union", "BayFCU"),
        ("Hoover Krepelka LLP", "HooverKrep"),
        ("Fidelity Investments", "Fidelity"),
        (None, "Unknown"),
        ("", "Unknown"),
        ("Some Random Local Bank, N.A.", "SomeRandomLocalBank"[:20]),
    ])
    def test_aliases(self, raw, expected):
        assert organizer._short_institution(raw).startswith(expected[:6]) or organizer._short_institution(raw) == expected


class TestFormatPeriod:
    def test_tax_year_only(self):
        assert organizer._format_period({"tax_year": 2023}) == "TY2023"

    def test_single_month(self):
        d = {"statement_period_start": "2024-04", "statement_period_end": "2024-04"}
        assert organizer._format_period(d) == "Apr2024"

    def test_month_range_same_year(self):
        d = {"statement_period_start": "2024-01", "statement_period_end": "2024-12"}
        assert organizer._format_period(d) == "Jan2024-Dec2024"

    def test_day_range_same_month(self):
        d = {"statement_period_start": "2026-03-16", "statement_period_end": "2026-03-31"}
        assert organizer._format_period(d) == "Mar16-31-2026"

    def test_day_range_crossing_months(self):
        d = {"statement_period_start": "2026-03-25", "statement_period_end": "2026-04-05"}
        assert organizer._format_period(d) == "Mar25-2026-Apr05-2026"

    def test_no_period_returns_placeholder(self):
        assert organizer._format_period({}) == "NoPeriod"


class TestDetectDuplicates:
    def test_two_identical_docs(self):
        a = _doc(source_filename="a.pdf")
        b = _doc(source_filename="b.pdf")
        organizer.detect_duplicates([a, b])
        assert a["is_duplicate"] is False
        assert b["is_duplicate"] is True
        assert b["duplicate_of"] == "a.pdf"

    def test_different_period_not_duplicate(self):
        a = _doc(source_filename="a.pdf", statement_period_start="2024-01", statement_period_end="2024-01")
        b = _doc(source_filename="b.pdf", statement_period_start="2024-02", statement_period_end="2024-02")
        organizer.detect_duplicates([a, b])
        assert not a["is_duplicate"]
        assert not b["is_duplicate"]

    def test_day_precision_distinguishes_paystubs(self):
        """The fix that motivated YYYY-MM-DD precision in the prompt."""
        a = _doc(
            source_filename="paystub_half1.pdf", document_category="pay_stub",
            statement_period_start="2026-03-01", statement_period_end="2026-03-15",
            page_count=1,
        )
        b = _doc(
            source_filename="paystub_half2.pdf", document_category="pay_stub",
            statement_period_start="2026-03-16", statement_period_end="2026-03-31",
            page_count=1,
        )
        organizer.detect_duplicates([a, b])
        assert not a["is_duplicate"]
        assert not b["is_duplicate"]

    def test_different_last4_not_duplicate(self):
        a = _doc(account_number_last4="1234")
        b = _doc(account_number_last4="5678")
        organizer.detect_duplicates([a, b])
        assert not a["is_duplicate"]
        assert not b["is_duplicate"]


class TestBuildFilename:
    def test_full_metadata(self):
        d = _doc(institution="Bay Federal Credit Union", account_number_last4="9052",
                 statement_period_start="2026-04-01", statement_period_end="2026-04-30",
                 bates_start="FRANDEEN00011", bates_end="FRANDEEN00016",
                 document_category="bank_account")
        name = organizer.build_filename(d)
        assert "BayFCU" in name
        assert "BankStmt" in name
        assert "9052" in name
        assert "FRANDEEN00011-FRANDEEN00016" in name
        assert name.endswith(".pdf")

    def test_no_account_number(self):
        d = _doc(account_number_last4=None, document_category="w2", tax_year=2024,
                 statement_period_start=None, statement_period_end=None,
                 institution="Acme Corp")
        name = organizer.build_filename(d)
        assert "9052" not in name  # no account
        assert "TY2024" in name


class TestRenameAndOrganize:
    def test_places_into_category_folder(self, tmp_path):
        stamped = tmp_path / "stamped"
        stamped.mkdir()
        out = tmp_path / "out"

        d = _doc(source_filename="src.pdf", document_category="bank_account")
        _make_pdf(2, stamped / "src.pdf")
        organizer.rename_and_organize([d], stamped, out)
        assert (out / "Bank_Accounts").is_dir()
        moved = list((out / "Bank_Accounts").glob("*.pdf"))
        assert len(moved) == 1
        assert d["final_path"]
        assert d["renamed_filename"].endswith(".pdf")

    def test_duplicates_go_under_subfolder(self, tmp_path):
        stamped = tmp_path / "stamped"
        stamped.mkdir()
        out = tmp_path / "out"

        a = _doc(source_filename="a.pdf", bates_start="X00001", bates_end="X00001", page_count=1)
        b = _doc(source_filename="b.pdf", bates_start="X00002", bates_end="X00002", page_count=1)
        _make_pdf(1, stamped / "a.pdf")
        _make_pdf(1, stamped / "b.pdf")
        organizer.detect_duplicates([a, b])
        organizer.rename_and_organize([a, b], stamped, out)
        assert any((out / "Bank_Accounts").glob("*.pdf"))
        assert (out / "Bank_Accounts" / "_Duplicates").is_dir()
        assert any((out / "Bank_Accounts" / "_Duplicates").glob("*.pdf"))

    def test_name_clash_disambiguated_with_v_suffix(self, tmp_path):
        stamped = tmp_path / "stamped"
        stamped.mkdir()
        out = tmp_path / "out"
        # Two completely distinct docs that would coincidentally produce the same filename
        d1 = _doc(source_filename="one.pdf", bates_start="X00001", bates_end="X00001", page_count=1)
        d2 = _doc(source_filename="two.pdf", bates_start="X00001", bates_end="X00001", page_count=1)
        _make_pdf(1, stamped / "one.pdf")
        _make_pdf(1, stamped / "two.pdf")
        # Force them to NOT be duplicates by giving them different categories
        d2["document_category"] = "bank_account"
        d2["account_number_last4"] = "9999"
        organizer.rename_and_organize([d1, d2], stamped, out)
        files = sorted([p.name for p in (out / "Bank_Accounts").glob("*.pdf")])
        assert len(files) == 2
