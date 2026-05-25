"""Tests for backend.gap_detector."""
from __future__ import annotations

from datetime import date

import pytest

from backend.gap_detector import (
    Gap,
    _months_between,
    _next_month,
    _runs,
    detect_gaps,
)


def _doc(**overrides):
    base = {
        "source_filename": "x.pdf",
        "document_category": "bank_account",
        "institution": "Bank of America",
        "account_number_last4": "1234",
        "statement_period_start": None,
        "statement_period_end": None,
        "tax_year": None,
        "schedules_present": [],
        "page_count": 5,
        "is_duplicate": False,
    }
    base.update(overrides)
    return base


class TestMonthsBetween:
    def test_single_month(self):
        assert _months_between(date(2024, 5, 1), date(2024, 5, 31)) == ["2024-05"]

    def test_three_months(self):
        out = _months_between(date(2024, 1, 1), date(2024, 3, 1))
        assert out == ["2024-01", "2024-02", "2024-03"]

    def test_crosses_year(self):
        out = _months_between(date(2024, 11, 1), date(2025, 2, 1))
        assert out == ["2024-11", "2024-12", "2025-01", "2025-02"]

    def test_end_before_start(self):
        assert _months_between(date(2024, 6, 1), date(2024, 5, 1)) == []


class TestNextMonth:
    def test_within_year(self):
        assert _next_month("2024-05") == "2024-06"

    def test_year_rollover(self):
        assert _next_month("2024-12") == "2025-01"


class TestRuns:
    def test_consecutive_collapse(self):
        runs = _runs(["2024-01", "2024-02", "2024-03"])
        assert runs == [("2024-01", "2024-03")]

    def test_gap_breaks_run(self):
        runs = _runs(["2024-01", "2024-02", "2024-04"])
        assert runs == [("2024-01", "2024-02"), ("2024-04", "2024-04")]

    def test_empty(self):
        assert _runs([]) == []


class TestStatementGaps:
    def test_full_miss_when_no_docs(self):
        gaps = detect_gaps([], date(2024, 1, 1), date(2024, 6, 30))
        # No retirement docs, so SPD gap is not raised either.
        # Tax/paystub gaps fire from defaults; bank gaps require an account, so only tax + paystub here.
        assert all(g.gap_type != "missing_statement_period" for g in gaps)

    def test_complete_coverage_no_gaps(self):
        docs = [
            _doc(statement_period_start="2024-01", statement_period_end="2024-01"),
            _doc(statement_period_start="2024-02", statement_period_end="2024-02"),
            _doc(statement_period_start="2024-03", statement_period_end="2024-03"),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 3, 31))
        statement_gaps = [g for g in gaps if g.gap_type == "missing_statement_period"]
        assert statement_gaps == []

    def test_partial_coverage_gap_collapsed_as_range(self):
        docs = [
            _doc(statement_period_start="2024-01", statement_period_end="2024-01"),
            _doc(statement_period_start="2024-04", statement_period_end="2024-04"),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 4, 30))
        statement_gaps = [g for g in gaps if g.gap_type == "missing_statement_period"]
        assert len(statement_gaps) == 1
        assert "2024-02 through 2024-03" in statement_gaps[0].missing_period

    def test_duplicates_dont_satisfy_coverage(self):
        docs = [
            _doc(statement_period_start="2024-01", statement_period_end="2024-01"),
            _doc(statement_period_start="2024-02", statement_period_end="2024-02", is_duplicate=True),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 2, 28))
        statement_gaps = [g for g in gaps if g.gap_type == "missing_statement_period"]
        assert any("2024-02" in g.missing_period for g in statement_gaps)

    def test_separate_accounts_treated_separately(self):
        docs = [
            _doc(statement_period_start="2024-01", statement_period_end="2024-01", account_number_last4="1111"),
            _doc(statement_period_start="2024-01", statement_period_end="2024-01", account_number_last4="2222"),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 2, 28))
        # Each account is missing 2024-02
        statement_gaps = [g for g in gaps if g.gap_type == "missing_statement_period"]
        assert len(statement_gaps) == 2

    def test_severity_high_when_more_than_half_missing(self):
        docs = [_doc(statement_period_start="2024-01", statement_period_end="2024-01")]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 12, 31))
        statement_gaps = [g for g in gaps if g.gap_type == "missing_statement_period"]
        assert statement_gaps[0].severity == "high"


class TestTaxGaps:
    def test_all_three_years_missing(self):
        gaps = detect_gaps([], date(2024, 1, 1), date(2027, 6, 1))
        # Should expect TY2024, TY2025, TY2026
        years_missing = [g.missing_period for g in gaps if g.gap_type == "missing_tax_year"]
        assert "TY2024" in years_missing
        assert "TY2025" in years_missing
        assert "TY2026" in years_missing

    def test_present_year_with_all_schedules_no_gap(self):
        docs = [
            _doc(document_category="tax_return_federal", tax_year=2024,
                 schedules_present=["B", "C", "D", "E"], institution="IRS", account_number_last4=None),
            _doc(document_category="tax_return_federal", tax_year=2025,
                 schedules_present=["B", "C", "D", "E"], institution="IRS", account_number_last4=None),
            _doc(document_category="tax_return_federal", tax_year=2026,
                 schedules_present=["B", "C", "D", "E"], institution="IRS", account_number_last4=None),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2027, 6, 1))
        assert not any(g.gap_type == "missing_tax_year" for g in gaps)
        assert not any(g.gap_type == "missing_tax_schedule" for g in gaps)

    def test_missing_schedule_flagged(self):
        docs = [
            _doc(document_category="tax_return_federal", tax_year=2024,
                 schedules_present=["B", "C"], institution="IRS", account_number_last4=None),
            _doc(document_category="tax_return_federal", tax_year=2025,
                 schedules_present=["B", "C", "D", "E"], institution="IRS", account_number_last4=None),
            _doc(document_category="tax_return_federal", tax_year=2026,
                 schedules_present=["B", "C", "D", "E"], institution="IRS", account_number_last4=None),
        ]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2027, 6, 1))
        sched_gaps = [g for g in gaps if g.gap_type == "missing_tax_schedule"]
        missing = {g.missing_period for g in sched_gaps}
        assert missing == {"Schedule D", "Schedule E"}


class TestPaystubGaps:
    def test_full_year_present_no_gap(self):
        docs = [
            _doc(document_category="pay_stub",
                 statement_period_start=f"2024-{m:02d}-01",
                 statement_period_end=f"2024-{m:02d}-28",
                 institution="Acme", account_number_last4="1111", page_count=1)
            for m in range(1, 13)
        ]
        gaps = detect_gaps(docs, date(2020, 1, 1), date(2024, 12, 31))
        paystub_gaps = [g for g in gaps if g.gap_type == "missing_paystub_period"]
        assert paystub_gaps == []

    def test_only_recent_months_present_flags_earlier_months(self):
        docs = [
            _doc(document_category="pay_stub",
                 statement_period_start="2024-12-01", statement_period_end="2024-12-15",
                 institution="Acme", account_number_last4="1111", page_count=1),
        ]
        gaps = detect_gaps(docs, date(2020, 1, 1), date(2024, 12, 31))
        paystub_gaps = [g for g in gaps if g.gap_type == "missing_paystub_period"]
        assert paystub_gaps  # something is missing
        assert any("2024-01" in g.missing_period for g in paystub_gaps)


class TestOptionalCoveragePeriod:
    """Per business rule: inventory is primary; gap detection is opt-in via period."""

    def test_no_period_returns_no_gaps(self):
        docs = [_doc(document_category="retirement_401k",
                     statement_period_start="2024-01", statement_period_end="2024-12",
                     institution="Fidelity", account_number_last4="0001", page_count=4)]
        assert detect_gaps(docs) == []
        assert detect_gaps(docs, None, None) == []

    def test_only_end_supplied_defaults_start_to_five_years_back(self):
        docs = [_doc(document_category="bank_account",
                     statement_period_start="2024-01", statement_period_end="2024-01",
                     institution="BoA", account_number_last4="1111")]
        gaps = detect_gaps(docs, coverage_end=date(2024, 12, 31))
        # Should produce some statement gaps because 5 years > 1 month of coverage.
        assert any(g.gap_type == "missing_statement_period" for g in gaps)

    def test_only_start_supplied_defaults_end_to_today(self):
        gaps = detect_gaps([], coverage_start=date(2020, 1, 1))
        assert isinstance(gaps, list)


class TestRetirementSpdHeuristic:
    def test_no_retirement_no_gap(self):
        gaps = detect_gaps([], date(2024, 1, 1), date(2024, 12, 31))
        assert not any(g.gap_type == "missing_summary_plan_document" for g in gaps)

    def test_retirement_present_triggers_spd_recommendation(self):
        docs = [_doc(document_category="retirement_401k",
                     statement_period_start="2024-01", statement_period_end="2024-12",
                     institution="Fidelity", account_number_last4="0001", page_count=4)]
        gaps = detect_gaps(docs, date(2024, 1, 1), date(2024, 12, 31))
        assert any(g.gap_type == "missing_summary_plan_document" for g in gaps)
