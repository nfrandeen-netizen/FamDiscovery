"""Bates numbering — sort, assign ranges, stamp PDFs.

Public surface:
    assign_bates(docs, prefix, start=1) -> list[dict]
        Returns docs in deterministic sort order with bates_start/bates_end set.

    stamp_pdf(src_path, dest_path, bates_label) -> None
        Writes a stamped copy of the PDF with `bates_label` on the bottom-right of page 1.

    stamp_all(docs, src_dir, dest_dir) -> None
        Stamps every doc using the bates_start label and writes to dest_dir/<original_filename>.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

PAD_WIDTH = 5  # FRANDEEN00001


# Sort order across categories — controls Bates assignment order.
CATEGORY_SORT_ORDER = [
    "tax_return_federal", "tax_return_state",
    "w2", "1099_div", "1099_int", "1099_nec",
    "pay_stub",
    "bank_account",
    "credit_card",
    "investment_brokerage",
    "retirement_401k", "retirement_ira", "retirement_pension", "qdro_pension",
    "mortgage_statement", "heloc", "deed", "escrow", "appraisal",
    "business_schedule_c", "business_k1", "business_pl",
    "life_insurance",
    "other",
]


def _format_label(prefix: str, n: int) -> str:
    return f"{prefix}{n:0{PAD_WIDTH}d}"


def _sort_key(doc: dict[str, Any]) -> tuple:
    cat = doc.get("document_category") or "other"
    cat_idx = CATEGORY_SORT_ORDER.index(cat) if cat in CATEGORY_SORT_ORDER else len(CATEGORY_SORT_ORDER)
    period = doc.get("statement_period_start") or doc.get("tax_year") or ""
    if isinstance(period, int):
        period = f"{period}-01"
    institution = (doc.get("institution") or "").lower()
    account = doc.get("account_number_last4") or ""
    filename = doc.get("source_filename") or ""
    return (cat_idx, str(period), institution, account, filename)


def assign_bates(
    docs: list[dict[str, Any]],
    prefix: str,
    start: int = 1,
) -> list[dict[str, Any]]:
    """Sort docs, assign per-doc Bates ranges, return sorted list."""
    if not prefix or not prefix.isalnum():
        raise ValueError(f"Bates prefix must be alphanumeric, got {prefix!r}")
    sorted_docs = sorted(docs, key=_sort_key)
    next_num = start
    for doc in sorted_docs:
        page_count = doc.get("page_count") or 1
        if page_count < 1:
            page_count = 1
        doc["bates_start"] = _format_label(prefix, next_num)
        doc["bates_end"] = _format_label(prefix, next_num + page_count - 1)
        doc["bates_prefix"] = prefix
        doc["bates_start_num"] = next_num
        doc["bates_end_num"] = next_num + page_count - 1
        next_num += page_count
    return sorted_docs


def stamp_pdf(
    src_path: Path,
    dest_path: Path,
    prefix: str,
    start_num: int,
    pad: int = PAD_WIDTH,
) -> list[str]:
    """Stamp every page of src_path with a sequential Bates label and write to dest_path.

    Returns the list of labels applied (one per page) so callers can verify
    the ending number matches their expected bates_end.
    """
    reader = PdfReader(str(src_path))
    if not reader.pages:
        raise ValueError(f"{src_path} has no pages")

    writer = PdfWriter()
    labels: list[str] = []

    for offset, page in enumerate(reader.pages):
        label = f"{prefix}{(start_num + offset):0{pad}d}"
        labels.append(label)

        media = page.mediabox
        page_w = float(media.width)
        page_h = float(media.height)

        overlay_buf = BytesIO()
        c = canvas.Canvas(overlay_buf, pagesize=(page_w, page_h))
        c.setFont("Helvetica-Bold", 10)
        margin = 0.4 * inch
        c.drawRightString(page_w - margin, margin, label)
        c.save()
        overlay_buf.seek(0)
        overlay_page = PdfReader(overlay_buf).pages[0]

        page.merge_page(overlay_page)
        writer.add_page(page)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with dest_path.open("wb") as fh:
        writer.write(fh)
    return labels


def stamp_all(
    docs: list[dict[str, Any]],
    src_dir: Path,
    dest_dir: Path,
) -> None:
    """Stamp every doc and write to dest_dir/<source_filename>."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    for doc in docs:
        src = src_dir / doc["source_filename"]
        dest = dest_dir / doc["source_filename"]
        stamp_pdf(
            src,
            dest,
            prefix=doc["bates_prefix"],
            start_num=doc["bates_start_num"],
        )
