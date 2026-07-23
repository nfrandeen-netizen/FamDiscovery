"""End-to-end orchestration: extract -> bates -> organize -> gap-detect -> report.

Produces an output bundle under `out_dir` containing:
  - <Category folders>/<Renamed Bates-stamped PDFs>
  - manifest.json
  - <CaseNumber>_Inventory_Report.pdf
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any, Callable

from . import bates, excel_exporter, extractor, gap_detector, organizer, report_generator

log = logging.getLogger(__name__)

# A classifier: takes an iterable of PDF paths, returns one record per document.
ExtractFn = Callable[[list[Path]], list[dict[str, Any]]]


def run_pipeline(
    samples_dir: Path,
    out_dir: Path,
    matter: dict[str, Any],
    production: dict[str, Any],
    bates_prefix: str,
    bates_start: int = 1,
    extract_fn: ExtractFn | None = None,
    purge_sources: bool = False,
) -> dict[str, Any]:
    """Run the full inventory pipeline. Returns a summary dict.

    `extract_fn` is the classification step. It defaults to the live Claude
    extractor (`extractor.extract_documents`, needs an API key). The offline
    demo passes `demo_extractor.extract_documents` instead, so the whole
    pipeline runs with no network access.

    `purge_sources` (zero-retention mode): when True, the original source PDFs
    are deleted from `samples_dir` after the deliverable bundle is written, so
    no client documents are retained once processing succeeds. Off by default
    so the caller keeps their inputs unless they opt in.
    """
    out_dir = Path(out_dir)
    samples_dir = Path(samples_dir)
    extract_fn = extract_fn or extractor.extract_documents

    pdfs = sorted(samples_dir.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"No PDFs found in {samples_dir}")

    log.info("Step 1/5: extracting %d documents", len(pdfs))
    docs = extract_fn(pdfs)
    for d in docs:
        organizer.normalize_doc(d)

    log.info("Step 2/5: detecting duplicates")
    organizer.detect_duplicates(docs)

    log.info("Step 3/5: assigning Bates numbers")
    docs = bates.assign_bates(docs, prefix=bates_prefix, start=bates_start)

    stamped_dir = out_dir / "_stamped"
    log.info("Step 4/5: stamping PDFs and organizing into folders")
    bates.stamp_all(docs, samples_dir, stamped_dir)
    organizer.rename_and_organize(docs, stamped_dir, out_dir)
    # Remove the staging directory; the final bundle is in the category folders.
    _rm_dir(stamped_dir)

    log.info("Step 5/5: gap detection and report generation")
    coverage_start, coverage_end = _resolve_discovery_period(matter, production)
    gaps = gap_detector.detect_gaps(docs, coverage_start, coverage_end)

    case_no = matter.get("case_number", "MATTER").replace(" ", "_")
    report_path = out_dir / f"{case_no}_Inventory_Report.pdf"
    report_generator.generate_report(matter, production, docs, gaps, report_path)

    excel_path = out_dir / f"{case_no}_Inventory.xlsx"
    excel_exporter.generate_excel(matter, production, docs, gaps, excel_path)

    manifest = {
        "matter": _serializable(matter),
        "production": _serializable(production),
        "bates_prefix": bates_prefix,
        "documents": [
            {k: v for k, v in d.items() if k != "source_path"}
            for d in docs
        ],
        "gaps": [g.to_dict() for g in gaps],
        "totals": {
            "files": len(docs),
            "pages": sum(d.get("page_count") or 0 for d in docs),
            "duplicates": sum(1 for d in docs if d.get("is_duplicate")),
            "needs_review": sum(1 for d in docs if d.get("requires_manual_review")),
            "gaps": len(gaps),
        },
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")

    purged = 0
    if purge_sources:
        # Zero-retention mode: the deliverable is written, so the source client
        # documents are no longer needed — delete them. Only runs on success.
        for pdf in pdfs:
            try:
                pdf.unlink()
                purged += 1
            except OSError:
                log.warning("could not purge source file %s", pdf.name)
        log.info("Zero-retention: purged %d source document(s) from %s", purged, samples_dir)

    log.info("Done. Bundle written to %s", out_dir)
    return {
        "out_dir": str(out_dir),
        "report_path": str(report_path),
        "excel_path": str(excel_path),
        "manifest_path": str(manifest_path),
        "totals": manifest["totals"],
    }


def _rm_dir(path: Path) -> None:
    if not path.exists():
        return
    for child in path.iterdir():
        if child.is_dir():
            _rm_dir(child)
        else:
            child.unlink()
    path.rmdir()


def _to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise TypeError(f"Cannot coerce to date: {value!r}")


def _resolve_discovery_period(matter: dict, production: dict) -> tuple[date | None, date | None]:
    """Determine the coverage period gap detection should run against.

    Priority order, most specific first:
      1. production['discovery_period_start'] / ['discovery_period_end']  (per-RFP range)
      2. matter['date_of_marriage'] / matter['date_of_separation']         (full marriage)
      3. None, None — gap detection is skipped, inventory still produced.
    """
    start = _to_date(production.get("discovery_period_start"))
    end = _to_date(production.get("discovery_period_end"))
    if start is None:
        start = _to_date(matter.get("date_of_marriage"))
    if end is None:
        end = _to_date(matter.get("date_of_separation"))
    return start, end


def _serializable(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in d.items()}


# ---------------------------------------------------------------------------
# CLI entry — `python -m backend.pipeline` runs the demo pipeline on samples/.
# ---------------------------------------------------------------------------

def _demo_run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    project_root = Path(__file__).resolve().parent.parent

    matter = {
        "case_number": "SAMPLE-001",
        "county": "Santa Clara",
        "attorney_name": "Sample Attorney, Esq.",
        "firm_name": "Sample Firm LLP",
        "opposing_counsel_name": "Jane Smith, Esq.",
        "opposing_counsel_firm": "Smith & Associates LLP",
        "opposing_counsel_abbr": "SA",
        # DOM/DOS are optional — included here for demo but the system works without them.
        "date_of_marriage": None,
        "date_of_separation": "2026-05-01",
    }
    production = {
        "producing_party": "Petitioner",
        "date_received": date.today().isoformat(),
        "date_processed": date.today().isoformat(),
        "date_delivered": date.today().isoformat(),
        "delivery_method": "Secure download link",
        # The actual date range the Request for Production asked for.
        "discovery_period_start": "2021-01-01",
        "discovery_period_end":   "2026-05-01",
    }

    summary = run_pipeline(
        samples_dir=project_root / "samples",
        out_dir=project_root / "output" / matter["case_number"],
        matter=matter,
        production=production,
        bates_prefix=matter["opposing_counsel_abbr"],
        bates_start=1,
    )
    print("\n=== Pipeline complete ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    _demo_run()
