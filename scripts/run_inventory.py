"""Run the inventory pipeline on a REAL production of documents.

    python -m scripts.run_inventory --input PATH --matter matter.json [options]

--input     A folder of PDFs, or a .zip of the production (extracted for you).
            Subfolders are searched recursively.
--matter    A JSON file describing the case. Copy matter.example.json and edit it.
--out       Where to write the deliverable bundle (default: output/<case_number>).
--bates-start  First Bates number (default: from the matter file, else 1).
--purge     Zero-retention: delete the WORKING COPIES after the run. Your
            original files under --input are never touched.
--dry-run   Inspect the production and validate the matter file WITHOUT calling
            the AI or spending anything. Use this first every time.

These should be YOUR OWN documents or a test set while you shake out bugs. For a
real client matter, confirm with your supervising attorney that documents may be
sent to the Anthropic API (ideally under a Zero Data Retention agreement), and
verify every classification, Bates range, and gap the tool reports — it is an
assistant, not the final word.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

from backend import pipeline

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_matter(path: Path) -> tuple[dict[str, Any], dict[str, Any], int]:
    if not path.exists():
        sys.exit(f"ERROR: matter file not found: {path}\n"
                 f"Copy matter.example.json and edit it.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"ERROR: {path} is not valid JSON ({exc}).")

    matter = data.get("matter") or {}
    production = data.get("production") or {}
    bates_start = int(data.get("bates_start", 1))

    if not matter.get("case_number"):
        sys.exit("ERROR: matter.case_number is required in the matter file.")
    if not matter.get("opposing_counsel_abbr"):
        sys.exit("ERROR: matter.opposing_counsel_abbr is required — it's the Bates prefix "
                 "(e.g. 'OC' -> OC00001).")
    return matter, production, bates_start


def _resolve_inputs(input_path: Path, work_dir: Path) -> list[Path]:
    """Return a flat list of PDF paths staged into work_dir (originals untouched)."""
    if not input_path.exists():
        sys.exit(f"ERROR: --input path not found: {input_path}")

    search_root = input_path
    if input_path.is_file():
        if input_path.suffix.lower() != ".zip":
            sys.exit(f"ERROR: --input must be a folder or a .zip file, got {input_path.name}")
        extract_dir = work_dir / "_extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(input_path) as zf:
            zf.extractall(extract_dir)
        search_root = extract_dir

    pdfs = sorted(p for p in search_root.rglob("*.pdf") if p.is_file())
    if not pdfs:
        sys.exit(f"ERROR: no PDF files found under {input_path}")

    # Stage working copies into a flat folder so the pipeline finds them and so
    # --purge never deletes the user's originals. Disambiguate name clashes.
    staged_dir = work_dir / "_incoming"
    staged_dir.mkdir(parents=True, exist_ok=True)
    seen: dict[str, int] = {}
    for pdf in pdfs:
        name = pdf.name
        if name in seen:
            seen[name] += 1
            name = f"{pdf.stem}_{seen[pdf.name]}{pdf.suffix}"
        else:
            seen[name] = 0
        shutil.copy2(pdf, staged_dir / name)
    return sorted(staged_dir.glob("*.pdf"))


def _page_count(path: Path) -> int:
    from pypdf import PdfReader
    try:
        return len(PdfReader(str(path)).pages)
    except Exception:
        return 0


def _print_dry_run(staged: list[Path], matter: dict, production: dict) -> None:
    total_pages = sum(_page_count(p) for p in staged)
    print(f"\n=== Dry run — no AI calls, nothing billed ===")
    print(f"Matter        : {matter.get('case_number')}  (Bates prefix "
          f"{matter.get('opposing_counsel_abbr')})")
    period = (production.get("discovery_period_start"), production.get("discovery_period_end"))
    if period[0] or period[1]:
        print(f"Discovery period: {period[0] or '?'} to {period[1] or '?'}  (used for gap detection)")
    else:
        print("Discovery period: not set — gap detection will be skipped. Add "
              "discovery_period_start/end to the matter file to enable it.")
    print(f"Documents found : {len(staged)}")
    print(f"Total pages     : {total_pages}")
    print("\nFiles:")
    for p in staged:
        print(f"  {p.name}  ({_page_count(p)} pp)")
    print("\nEach document is one Anthropic API call (chunked if very long). You are "
          "billed per document — check current Claude Haiku pricing at "
          "https://www.anthropic.com/pricing .")
    print("Re-run without --dry-run to classify for real.")


def _print_summary(summary: dict, out_dir: Path) -> None:
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    docs = manifest["documents"]
    totals = summary["totals"]

    print("\n=== Inventory complete ===")
    print(f"  Documents inventoried : {totals['files']}")
    print(f"  Total pages           : {totals['pages']}")
    print(f"  Duplicates flagged    : {totals['duplicates']}")
    print(f"  Docs needing review   : {totals['needs_review']}")
    print(f"  Production gaps found : {totals['gaps']}")

    flagged = [d for d in docs if d.get("requires_manual_review") or d.get("confidence") == "low"]
    if flagged:
        print(f"\n--- CHECK THESE {len(flagged)} DOCUMENT(S) BY HAND ---")
        for d in flagged:
            reason = d.get("review_reason") or ("low confidence" if d.get("confidence") == "low" else "flagged")
            print(f"  [{d.get('confidence')}] {d.get('renamed_filename') or d.get('source_filename')}")
            print(f"        category: {d.get('document_category')}  |  why: {reason}")
    else:
        print("\nNo documents were flagged for manual review — still spot-check a few.")

    print("\n  Deliverables:")
    print(f"    Inventory report (PDF): {summary['report_path']}")
    print(f"    Inventory (Excel)     : {summary['excel_path']}")
    print(f"    Machine-readable      : {summary['manifest_path']}")
    print(f"    Organized bundle      : {summary['out_dir']}")
    print("\nReminder: verify the classifications, Bates ranges, and gaps before "
          "relying on them in a matter.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True, type=Path,
                        help="Folder of PDFs, or a .zip of the production")
    parser.add_argument("--matter", required=True, type=Path,
                        help="Matter JSON file (copy matter.example.json)")
    parser.add_argument("--out", type=Path, default=None,
                        help="Output folder (default: output/<case_number>)")
    parser.add_argument("--bates-start", type=int, default=None,
                        help="First Bates number (overrides the matter file)")
    parser.add_argument("--purge", action="store_true",
                        help="Delete working copies after the run (originals untouched)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Inspect and validate only — no AI calls, nothing billed")
    args = parser.parse_args()

    matter, production, bates_start = _load_matter(args.matter)
    if args.bates_start is not None:
        bates_start = args.bates_start

    case_no = str(matter["case_number"]).replace(" ", "_")
    out_dir = args.out or (PROJECT_ROOT / "output" / case_no)
    out_dir = Path(out_dir)
    work_dir = out_dir / "_work"

    # try/finally guarantees the working copies of the documents are removed even
    # if the run errors out or is interrupted — important for sensitive files.
    try:
        staged = _resolve_inputs(args.input, work_dir)

        if args.dry_run:
            _print_dry_run(staged, matter, production)
            return

        if not os.getenv("ANTHROPIC_API_KEY", "").strip():
            sys.exit("ERROR: ANTHROPIC_API_KEY is not set. Add it to .env (copy .env.example) "
                     "or run: python set_api_key.py\n"
                     "Tip: run with --dry-run first to check your files without a key.")

        import logging
        logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")

        print(f"\nClassifying {len(staged)} document(s) with Claude — this calls the Anthropic API.")
        summary = pipeline.run_pipeline(
            samples_dir=staged[0].parent,
            out_dir=out_dir,
            matter=matter,
            production=production,
            bates_prefix=matter["opposing_counsel_abbr"],
            bates_start=bates_start,
            purge_sources=args.purge,   # deletes the staged working copies only
        )
        _print_summary(summary, out_dir)
    finally:
        # Remove extraction/staging scaffolding; the deliverable bundle stays.
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
