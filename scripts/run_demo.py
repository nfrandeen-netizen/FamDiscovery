"""One-command, no-API-key demo of the full FamDiscovery pipeline.

    python -m scripts.run_demo                 # 50-document production
    python -m scripts.run_demo --preset 100    # larger production
    python -m scripts.run_demo --keep          # keep generated sample PDFs

What it does, end to end, with no network access:
  1. Generates a synthetic discovery production (fictional financial PDFs)
     into a temp folder, each PDF carrying an embedded ground-truth label.
  2. Runs the real inventory pipeline in OFFLINE mode — the only swap is the
     classifier, which reads the embedded labels instead of calling Claude.
     Bates numbering, deduplication, folder organization, gap detection, the
     PDF report and the Excel inventory are all the production code.
  3. Prints where the deliverable bundle landed.

The point: a reviewer can clone the repo and watch the whole thing work in one
command, then open the generated Inventory Report PDF and Excel to see the
deliverable — without needing an Anthropic API key.
"""
from __future__ import annotations

import argparse
import logging
import shutil
from datetime import date
from pathlib import Path

from backend import demo_extractor, pipeline
from scripts.generate_test_docs import PRESETS, generate_set

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# A fixed, obviously-fictional matter used for the demo report header.
DEMO_MATTER = {
    "case_number": "DEMO-2026-001",
    "county": "Santa Clara",
    "attorney_name": "Alex Rivera, Esq.",
    "firm_name": "Rivera Family Law Group LLP",
    "opposing_counsel_name": "Jordan Lee, Esq.",
    "opposing_counsel_firm": "Lee & Partners LLP",
    "opposing_counsel_abbr": "LP",
    "date_of_marriage": None,
    "date_of_separation": "2026-05-01",
}
DEMO_PRODUCTION = {
    "producing_party": "Respondent",
    "date_received": date.today().isoformat(),
    "date_processed": date.today().isoformat(),
    "date_delivered": date.today().isoformat(),
    "delivery_method": "Secure download link",
    "discovery_period_start": "2024-01-01",
    "discovery_period_end": "2026-05-01",
}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--preset", type=int, choices=sorted(PRESETS.keys()), default=50,
                        help="Target production size (default: 50)")
    parser.add_argument("--seed", type=int, default=42,
                        help="RNG seed for reproducible sample docs (default: 42)")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "output" / DEMO_MATTER["case_number"],
                        help="Where to write the deliverable bundle")
    parser.add_argument("--samples", type=Path, default=None,
                        help="Where to write generated sample PDFs (default: a temp folder)")
    parser.add_argument("--keep", action="store_true",
                        help="Keep the generated sample PDFs instead of deleting them")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")

    samples_dir = args.samples or (PROJECT_ROOT / "output" / "_demo_samples")
    samples_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n[1/2] Generating a synthetic {args.preset}-document production -> {samples_dir}")
    result = generate_set(
        out_dir=samples_dir,
        seed=args.seed,
        holder_name="Jane Q. Sample",
        spouse_name="John Q. Sample",
        **PRESETS[args.preset],
    )
    total = sum(result["counts"].values())
    print(f"      Generated {total} fictional PDFs (each carries an embedded ground-truth label).")

    print(f"\n[2/2] Running the inventory pipeline OFFLINE (no API key) -> {args.out}")
    summary = pipeline.run_pipeline(
        samples_dir=samples_dir,
        out_dir=args.out,
        matter=DEMO_MATTER,
        production=DEMO_PRODUCTION,
        bates_prefix=DEMO_MATTER["opposing_counsel_abbr"],
        bates_start=1,
        extract_fn=demo_extractor.extract_documents,
    )

    if not args.keep:
        shutil.rmtree(samples_dir, ignore_errors=True)

    totals = summary["totals"]
    print("\n=== Demo complete ===")
    print(f"  Documents inventoried : {totals['files']}")
    print(f"  Total pages           : {totals['pages']}")
    print(f"  Duplicates flagged    : {totals['duplicates']}")
    print(f"  Docs needing review   : {totals['needs_review']}")
    print(f"  Production gaps found : {totals['gaps']}")
    print("\n  Deliverables:")
    print(f"    Inventory report (PDF): {summary['report_path']}")
    print(f"    Inventory (Excel)     : {summary['excel_path']}")
    print(f"    Machine-readable      : {summary['manifest_path']}")
    print(f"    Organized bundle      : {summary['out_dir']}")


if __name__ == "__main__":
    main()
