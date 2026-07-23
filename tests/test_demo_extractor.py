"""Tests for backend.demo_extractor and the offline pipeline path.

These exercise the ground-truth round trip end to end: the synthetic generator
embeds a classification into a PDF, and the demo extractor reads it back in the
exact schema the live Claude extractor emits.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from pypdf import PdfWriter

from backend import demo_extractor, extractor, pipeline
from scripts.generate_test_docs import (
    BANKS,
    EMPLOYERS,
    gen_bank_statement,
    gen_pay_stub,
    gen_tax_return_federal,
)


def _blank_pdf_without_truth(dest: Path) -> Path:
    """A PDF that carries no embedded ground-truth key (stands in for a real doc)."""
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with dest.open("wb") as f:
        w.write(f)
    return dest


class TestGroundTruthRoundTrip:
    def test_bank_statement_fields(self, tmp_path: Path):
        pdf = tmp_path / "bank.pdf"
        gen_bank_statement(
            BANKS[0], "Jane Q. Public", "1 Main St, San Jose, CA 95112",
            date(2025, 3, 1), date(2025, 3, 31), "9876543210", 5000.0, pdf,
        )
        rec = demo_extractor.extract_document(pdf)

        assert rec["document_category"] == "bank_account"
        assert rec["institution"] == BANKS[0].name
        assert rec["account_number_last4"] == "3210"
        assert rec["account_holder"] == "Jane Q. Public"
        assert rec["statement_period_start"] == "2025-03"
        assert rec["statement_period_end"] == "2025-03"
        assert rec["confidence"] == "high"
        assert rec["requires_manual_review"] is False
        assert rec["source_filename"] == "bank.pdf"

    def test_schema_matches_live_extractor(self, tmp_path: Path):
        """Every key the live extractor produces must be present, and no gaps."""
        pdf = tmp_path / "bank.pdf"
        gen_bank_statement(
            BANKS[0], "Jane Q. Public", "1 Main St", date(2025, 3, 1),
            date(2025, 3, 31), "9876543210", 5000.0, pdf,
        )
        rec = demo_extractor.extract_document(pdf)
        for key in extractor.EXPECTED_KEYS:
            assert key in rec, f"missing key {key}"

    def test_pay_stub_carries_check_and_pay_type(self, tmp_path: Path):
        pdf = tmp_path / "stub.pdf"
        gen_pay_stub(
            EMPLOYERS[0], "Jane Q. Public", "1 Main St", date(2026, 1, 1),
            date(2026, 1, 14), date(2026, 1, 17), "1111222233",
            "RSU", "778899", pdf,
        )
        rec = demo_extractor.extract_document(pdf)
        assert rec["document_category"] == "pay_stub"
        assert rec["pay_type"] == "RSU"
        assert rec["check_number"] == "778899"
        assert rec["gross_amount"] is not None
        # Day-precision period is preserved for pay stubs.
        assert rec["statement_period_start"] == "2026-01-01"

    def test_tax_return_year_is_int_and_schedules_preserved(self, tmp_path: Path):
        pdf = tmp_path / "1040.pdf"
        gen_tax_return_federal(
            "Jane Q. Public", "John Public", "1 Main St", 2024, ["B", "C", "D"], pdf,
        )
        rec = demo_extractor.extract_document(pdf)
        assert rec["document_category"] == "tax_return_federal"
        # Gap detection relies on tax_year being an int.
        assert rec["tax_year"] == 2024
        assert isinstance(rec["tax_year"], int)
        assert set(rec["schedules_present"]) == {"B", "C", "D"}


class TestMissingTruth:
    def test_pdf_without_truth_is_flagged_for_review(self, tmp_path: Path):
        pdf = _blank_pdf_without_truth(tmp_path / "real.pdf")
        rec = demo_extractor.extract_document(pdf)
        assert rec["document_category"] == "other"
        assert rec["requires_manual_review"] is True
        assert rec["confidence"] == "low"
        assert "no embedded ground truth" in rec["review_reason"]
        assert rec["source_filename"] == "real.pdf"


class TestBatchOrderPreserved:
    def test_batch_returns_one_record_per_input_in_order(self, tmp_path: Path):
        paths = []
        for i, holder in enumerate(["A Person", "B Person", "C Person"]):
            p = tmp_path / f"bank_{i}.pdf"
            gen_bank_statement(
                BANKS[0], holder, "1 Main St", date(2025, 3, 1),
                date(2025, 3, 31), f"99999999{i}0", 100.0, p,
            )
            paths.append(p)
        recs = demo_extractor.extract_documents(paths)
        assert [r["account_holder"] for r in recs] == ["A Person", "B Person", "C Person"]
        assert [r["source_filename"] for r in recs] == [p.name for p in paths]


class TestZeroRetention:
    """The offline pipeline runs end to end and honors purge_sources."""

    def _matter_production(self):
        matter = {"case_number": "TEST-1", "opposing_counsel_abbr": "TT"}
        production = {"discovery_period_start": "2025-01-01", "discovery_period_end": "2025-03-31"}
        return matter, production

    def _seed(self, samples: Path):
        samples.mkdir()
        for i in range(2):
            gen_bank_statement(
                BANKS[0], "Jane Q. Sample", "1 Main St", date(2025, 3, 1),
                date(2025, 3, 31), f"555500{i}0", 1000.0, samples / f"stmt_{i}.pdf",
            )

    def test_purge_sources_deletes_inputs_but_keeps_report(self, tmp_path: Path):
        samples = tmp_path / "samples"
        self._seed(samples)
        matter, production = self._matter_production()

        summary = pipeline.run_pipeline(
            samples_dir=samples,
            out_dir=tmp_path / "out",
            matter=matter,
            production=production,
            bates_prefix="TT",
            extract_fn=demo_extractor.extract_documents,
            purge_sources=True,
        )

        # Sources are gone; the deliverable bundle remains.
        assert list(samples.glob("*.pdf")) == []
        assert Path(summary["report_path"]).exists()
        assert Path(summary["manifest_path"]).exists()

    def test_sources_kept_by_default(self, tmp_path: Path):
        samples = tmp_path / "samples"
        self._seed(samples)
        matter, production = self._matter_production()

        pipeline.run_pipeline(
            samples_dir=samples,
            out_dir=tmp_path / "out",
            matter=matter,
            production=production,
            bates_prefix="TT",
            extract_fn=demo_extractor.extract_documents,
        )

        assert len(list(samples.glob("*.pdf"))) == 2
