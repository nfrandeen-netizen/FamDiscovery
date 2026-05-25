"""Excel export of the FamDiscovery inventory bundle.

Produces a workbook with three sheets:
  * Inventory   — one row per produced document
  * Gaps        — one row per detected gap
  * Matter Info — matter + production key/value details

Designed to be replaced by a user-provided template later; the column order
and headers here are intentionally explicit so they can be matched to a
template once the user uploads one.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .gap_detector import Gap
from .organizer import clean_institution
from .report_generator import DOC_TYPE_LABEL

NAVY_HEX = "1A2744"
AMBER_HEX = "FEF9E7"
RED_HEX = "C0392B"
GREEN_HEX = "1A6B3A"
GREY_HEX = "F2F2F2"

INVENTORY_HEADERS = [
    "Bates Range",
    "Document",
    "Institution",
    "Account Holder",
    "Account (Last 4)",
    "Period",
    "Pages",
    "Check Number",
    "Pay Type",
    "Tax Year",
    "Status",
    "Original Filename",
]

GAP_HEADERS = [
    "Account / Item",
    "Gap Type",
    "Missing",
    "Severity",
]


def generate_excel(
    matter: dict,
    production: dict,
    docs: list[dict],
    gaps: list[Gap],
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    inv = wb.active
    inv.title = "Inventory"
    _write_inventory(inv, docs)

    gap_ws = wb.create_sheet("Gaps")
    _write_gaps(gap_ws, gaps)

    info_ws = wb.create_sheet("Matter Info")
    _write_matter_info(info_ws, matter, production, docs, gaps)

    wb.save(out_path)
    return out_path


# ---------------------------------------------------------------------------
# Sheet writers
# ---------------------------------------------------------------------------

def _write_inventory(ws: Worksheet, docs: list[dict]) -> None:
    _write_header(ws, INVENTORY_HEADERS)

    for d in docs:
        status_bits = []
        if d.get("is_duplicate"):
            status_bits.append("DUPLICATE")
        if d.get("requires_manual_review"):
            status_bits.append("REVIEW")
        if d.get("error"):
            status_bits.append("EXTRACTION FAILED")
        status = " / ".join(status_bits)

        row = [
            _bates_range_str(d),
            DOC_TYPE_LABEL.get(d.get("document_category") or "other", "Document"),
            clean_institution(d.get("institution")) or "",
            d.get("account_holder") or "",
            (f"…{d['account_number_last4']}" if d.get("account_number_last4") else ""),
            _period_str(d),
            d.get("page_count") or "",
            d.get("check_number") or "",
            d.get("pay_type") or "",
            d.get("tax_year") or "",
            status,
            d.get("source_filename") or "",
        ]
        ws.append(row)

    _apply_status_row_fill(ws, status_col=INVENTORY_HEADERS.index("Status") + 1,
                           review_keywords=("DUPLICATE", "REVIEW", "EXTRACTION"))
    _autosize_columns(ws, max_width=42)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def _write_gaps(ws: Worksheet, gaps: list[Gap]) -> None:
    _write_header(ws, GAP_HEADERS)
    for g in gaps:
        ws.append([
            g.account_description,
            g.gap_type.replace("_", " "),
            g.missing_period,
            g.severity.upper(),
        ])
    _color_severity_column(ws, sev_col=GAP_HEADERS.index("Severity") + 1)
    _autosize_columns(ws, max_width=60)
    ws.freeze_panes = "A2"
    if gaps:
        ws.auto_filter.ref = ws.dimensions


def _write_matter_info(
    ws: Worksheet,
    matter: dict,
    production: dict,
    docs: list[dict],
    gaps: list[Gap],
) -> None:
    total_files = len(docs)
    total_pages = sum(d.get("page_count") or 0 for d in docs)
    bates_starts = [d.get("bates_start") for d in docs if d.get("bates_start")]
    bates_ends = [d.get("bates_end") for d in docs if d.get("bates_end")]
    bates_range = (
        f"{min(bates_starts)} – {max(bates_ends)}"
        if bates_starts and bates_ends else ""
    )

    discovery_start = production.get("discovery_period_start") or matter.get("date_of_marriage")
    discovery_end = production.get("discovery_period_end") or matter.get("date_of_separation")
    discovery_period = (
        f"{_date_str(discovery_start)} – {_date_str(discovery_end)}"
        if discovery_start and discovery_end
        else "Not specified (gap detection skipped)"
    )

    rows = [
        ("Case Number",         matter.get("case_number", "")),
        ("County",              matter.get("county", "")),
        ("Retaining Counsel",   _combine(matter.get("attorney_name"), matter.get("firm_name"))),
        ("Opposing Counsel",    _combine(matter.get("opposing_counsel_name"), matter.get("opposing_counsel_firm"))),
        ("Opposing Counsel Abbr (Bates Prefix)", matter.get("opposing_counsel_abbr", "")),
    ]
    # DOM/DOS only when supplied — they're optional context, not required.
    if matter.get("date_of_marriage"):
        rows.append(("Date of Marriage", _date_str(matter.get("date_of_marriage"))))
    if matter.get("date_of_separation"):
        rows.append(("Date of Separation", _date_str(matter.get("date_of_separation"))))

    rows.extend([
        ("", ""),  # spacer
        ("Producing Party",     production.get("producing_party", "")),
        ("Date Received",       _date_str(production.get("date_received"))),
        ("Date Processed",      _date_str(production.get("date_processed") or date.today())),
        ("Delivery Method",     production.get("delivery_method", "")),
        ("Discovery Period",    discovery_period),
        ("", ""),
        ("Total Documents",     total_files),
        ("Total Pages",         total_pages),
        ("Bates Range",         bates_range),
        ("Duplicates Detected", sum(1 for d in docs if d.get("is_duplicate"))),
        ("Docs Needing Review", sum(1 for d in docs if d.get("requires_manual_review"))),
        ("Gaps Identified",     len(gaps)),
    ])

    for label, value in rows:
        ws.append([label, value])

    # Style left column as bold labels
    bold = Font(bold=True)
    for r in range(1, ws.max_row + 1):
        cell = ws.cell(row=r, column=1)
        cell.font = bold

    _autosize_columns(ws, max_width=60)


# ---------------------------------------------------------------------------
# Styling helpers
# ---------------------------------------------------------------------------

def _write_header(ws: Worksheet, headers: list[str]) -> None:
    ws.append(headers)
    fill = PatternFill("solid", fgColor=NAVY_HEX)
    font = Font(bold=True, color="FFFFFF")
    border = Border(bottom=Side(style="thin", color="000000"))
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[1].height = 24


def _apply_status_row_fill(ws: Worksheet, status_col: int, review_keywords: tuple[str, ...]) -> None:
    amber = PatternFill("solid", fgColor=AMBER_HEX)
    for r in range(2, ws.max_row + 1):
        val = ws.cell(row=r, column=status_col).value or ""
        if any(k in str(val) for k in review_keywords):
            for c in range(1, ws.max_column + 1):
                ws.cell(row=r, column=c).fill = amber


def _color_severity_column(ws: Worksheet, sev_col: int) -> None:
    color_map = {"HIGH": RED_HEX, "MEDIUM": "B7791F", "LOW": GREEN_HEX}
    bold = Font(bold=True)
    for r in range(2, ws.max_row + 1):
        cell = ws.cell(row=r, column=sev_col)
        sev = (cell.value or "").upper()
        if sev in color_map:
            cell.font = Font(bold=True, color=color_map[sev])
        else:
            cell.font = bold
        # Light amber bg on entire gap row.
        for c in range(1, ws.max_column + 1):
            ws.cell(row=r, column=c).fill = PatternFill("solid", fgColor=AMBER_HEX)


def _autosize_columns(ws: Worksheet, max_width: int = 50) -> None:
    for col_idx in range(1, ws.max_column + 1):
        letter = get_column_letter(col_idx)
        max_len = 0
        for cell in ws[letter]:
            v = "" if cell.value is None else str(cell.value)
            for line in v.split("\n"):
                if len(line) > max_len:
                    max_len = len(line)
        ws.column_dimensions[letter].width = min(max(max_len + 2, 10), max_width)


# ---------------------------------------------------------------------------
# Field formatting
# ---------------------------------------------------------------------------

def _bates_range_str(d: dict) -> str:
    start = d.get("bates_start", "")
    end = d.get("bates_end", "")
    if not start:
        return ""
    if start == end or not end:
        return start
    return f"{start} – {end}"


def _period_str(d: dict) -> str:
    start = d.get("statement_period_start")
    end = d.get("statement_period_end")
    year = d.get("tax_year")
    if year and not start:
        return f"TY {year}"
    if start and end:
        if start == end:
            return _date_str(start)
        return f"{_date_str(start)} – {_date_str(end)}"
    if start:
        return _date_str(start)
    return ""


def _date_str(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, (date, datetime)):
        return value.strftime("%m/%d/%Y")
    if isinstance(value, str):
        try:
            parts = value.split("-")
            if len(parts) == 3:
                y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
                return f"{m:02d}/{d:02d}/{y:04d}"
            if len(parts) == 2:
                y, m = int(parts[0]), int(parts[1])
                return f"{m:02d}/{y:04d}"
        except (ValueError, IndexError):
            pass
        return value
    return str(value)


def _combine(name: str | None, firm: str | None) -> str:
    parts = [p.strip() for p in (name, firm) if p and p.strip()]
    return " — ".join(parts) if parts else ""
