"""Generate the FamDiscovery inventory report PDF using ReportLab.

Public surface:
    generate_report(
        matter: dict,
        production: dict,
        docs: list[dict],
        gaps: list[Gap],
        out_path: Path,
    ) -> Path
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .gap_detector import Gap
from .organizer import clean_institution as _clean_institution

NAVY = colors.HexColor("#1A2744")
AMBER_BG = colors.HexColor("#FEF9E7")
RED = colors.HexColor("#C0392B")
GREEN = colors.HexColor("#1A6B3A")
LIGHT_GREY = colors.HexColor("#F2F2F2")
BORDER = colors.HexColor("#BDBDBD")

# Display labels per category for section headers.
CATEGORY_DISPLAY = {
    "bank_account":          "Bank Account Statements",
    "credit_card":           "Credit Card Statements",
    "investment_brokerage":  "Investment / Brokerage Statements",
    "retirement_401k":       "Retirement — 401(k)",
    "retirement_ira":        "Retirement — IRA",
    "retirement_pension":    "Retirement — Pension",
    "qdro_pension":          "QDRO / Pension Documents",
    "tax_return_federal":    "Federal Tax Returns",
    "tax_return_state":      "State Tax Returns",
    "pay_stub":              "Pay Stubs",
    "w2":                    "W-2 Forms",
    "1099_div":              "1099-DIV",
    "1099_int":              "1099-INT",
    "1099_nec":              "1099-NEC",
    "mortgage_statement":    "Mortgage Statements",
    "heloc":                 "HELOC Statements",
    "deed":                  "Property Deeds",
    "escrow":                "Escrow Documents",
    "appraisal":             "Property Appraisals",
    "business_schedule_c":   "Business — Schedule C",
    "business_k1":           "Business — K-1",
    "business_pl":           "Business — Profit & Loss",
    "life_insurance":        "Life Insurance",
    "other":                 "Other Documents",
}

# Per-document short labels used in the "Document" column.
DOC_TYPE_LABEL = {
    "bank_account":          "Bank Statement",
    "credit_card":           "Credit Card Statement",
    "investment_brokerage":  "Brokerage Statement",
    "retirement_401k":       "401(k) Statement",
    "retirement_ira":        "IRA Statement",
    "retirement_pension":    "Pension Statement",
    "qdro_pension":          "QDRO / Pension Document",
    "tax_return_federal":    "Federal Tax Return",
    "tax_return_state":      "State Tax Return",
    "pay_stub":              "Pay Stub",
    "w2":                    "Form W-2",
    "1099_div":              "Form 1099-DIV",
    "1099_int":              "Form 1099-INT",
    "1099_nec":              "Form 1099-NEC",
    "mortgage_statement":    "Mortgage Statement",
    "heloc":                 "HELOC Statement",
    "deed":                  "Property Deed",
    "escrow":                "Escrow Document",
    "appraisal":             "Property Appraisal",
    "business_schedule_c":   "Schedule C",
    "business_k1":           "K-1",
    "business_pl":           "P&L Statement",
    "life_insurance":        "Life Insurance Document",
    "other":                 "Document",
}


SECTION_ORDER = [
    "tax_return_federal", "tax_return_state",
    "w2", "1099_div", "1099_int", "1099_nec",
    "pay_stub",
    "bank_account", "credit_card",
    "investment_brokerage",
    "retirement_401k", "retirement_ira", "retirement_pension", "qdro_pension",
    "mortgage_statement", "heloc", "deed", "escrow", "appraisal",
    "business_schedule_c", "business_k1", "business_pl",
    "life_insurance",
    "other",
]


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("title", parent=base["Title"],
                                fontName="Helvetica-Bold", fontSize=24,
                                textColor=NAVY, leading=28, alignment=1),
        "subtitle": ParagraphStyle("subtitle", parent=base["Normal"],
                                   fontName="Helvetica", fontSize=12,
                                   textColor=NAVY, leading=16, alignment=1, spaceAfter=22),
        "h1": ParagraphStyle("h1", parent=base["Heading1"],
                             fontName="Helvetica-Bold", fontSize=15,
                             textColor=colors.white, backColor=NAVY,
                             leading=20, leftIndent=8, spaceBefore=18, spaceAfter=10,
                             borderPadding=8),
        "h2": ParagraphStyle("h2", parent=base["Heading2"],
                             fontName="Helvetica-Bold", fontSize=12,
                             textColor=NAVY, leading=16, spaceBefore=10, spaceAfter=6),
        "body": ParagraphStyle("body", parent=base["BodyText"],
                               fontName="Helvetica", fontSize=11, leading=15),
        "small": ParagraphStyle("small", parent=base["BodyText"],
                                fontName="Helvetica", fontSize=9, leading=12,
                                textColor=colors.HexColor("#555555")),
        "cell": ParagraphStyle("cell", parent=base["BodyText"],
                               fontName="Helvetica", fontSize=10, leading=13),
        "cell_bold": ParagraphStyle("cellb", parent=base["BodyText"],
                                    fontName="Helvetica-Bold", fontSize=10, leading=13),
        "red": ParagraphStyle("red", parent=base["BodyText"],
                              fontName="Helvetica-Bold", fontSize=10, leading=13,
                              textColor=RED),
        "green": ParagraphStyle("green", parent=base["BodyText"],
                                fontName="Helvetica-Bold", fontSize=10, leading=13,
                                textColor=GREEN),
        "footer": ParagraphStyle("footer", parent=base["Normal"],
                                 fontName="Helvetica", fontSize=9,
                                 textColor=colors.grey, alignment=1),
    }


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def _kv_table(rows: list[tuple[str, str]], s):
    data = [[Paragraph(f"<b>{k}</b>", s["cell"]), Paragraph(v or "—", s["cell"])] for k, v in rows]
    t = Table(data, colWidths=[2.0 * inch, 4.2 * inch])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, LIGHT_GREY]),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _cover_page(matter: dict, production: dict, docs: list[dict], gaps: list[Gap], s) -> list:
    total_files = len(docs)
    total_pages = sum(d.get("page_count") or 0 for d in docs)
    bates_range = "—"
    if docs:
        firsts = [d.get("bates_start") for d in docs if d.get("bates_start")]
        lasts = [d.get("bates_end") for d in docs if d.get("bates_end")]
        if firsts and lasts:
            bates_range = f"{min(firsts)} – {max(lasts)}"

    matter_rows = [
        ("Case Number:",          matter.get("case_number", "")),
        ("County:",               matter.get("county", "")),
        ("Retaining Counsel:",    _combine(matter.get("attorney_name"), matter.get("firm_name"))),
        ("Opposing Counsel:",     _combine(matter.get("opposing_counsel_name"),
                                           matter.get("opposing_counsel_firm"))),
    ]
    # DOM/DOS are optional context — only show when explicitly provided.
    if matter.get("date_of_marriage"):
        matter_rows.append(("Date of Marriage:", _date_str(matter.get("date_of_marriage"))))
    if matter.get("date_of_separation"):
        matter_rows.append(("Date of Separation:", _date_str(matter.get("date_of_separation"))))

    discovery_start = production.get("discovery_period_start") or matter.get("date_of_marriage")
    discovery_end = production.get("discovery_period_end") or matter.get("date_of_separation")
    discovery_period = (
        f"{_date_str(discovery_start)} – {_date_str(discovery_end)}"
        if discovery_start and discovery_end
        else "Not specified (gap detection skipped)"
    )

    production_rows = [
        ("Producing Party:",     production.get("producing_party", "")),
        ("Date Received:",       _date_str(production.get("date_received"))),
        ("Date Processed:",      _date_str(production.get("date_processed") or date.today())),
        ("Discovery Period:",    discovery_period),
        ("Total Documents:",     str(total_files)),
        ("Total Pages:",         str(total_pages)),
        ("Bates Range:",         bates_range),
        ("Gaps Identified:",     str(len(gaps))),
    ]

    items = [
        Spacer(1, 0.6 * inch),
        Paragraph("DOCUMENT INVENTORY REPORT", s["title"]),
        Paragraph("Prepared by FamDiscovery — Document Inventory Specialists", s["subtitle"]),
        Spacer(1, 0.2 * inch),
        Paragraph("Matter Information", s["h1"]),
        _kv_table(matter_rows, s),
        Spacer(1, 0.2 * inch),
        Paragraph("Production Details", s["h1"]),
        _kv_table(production_rows, s),
        Spacer(1, 0.4 * inch),
        Paragraph(
            "This report inventories the documents received in the production above. "
            "Where a Discovery Period is provided, it also flags categories with apparent "
            "gaps in coverage. FamDiscovery is a document inventory service. This report "
            "is not legal advice.",
            s["small"]
        ),
        PageBreak(),
    ]
    return items


def _combine(name: str | None, firm: str | None) -> str:
    parts = [p.strip() for p in (name, firm) if p and p.strip()]
    return " — ".join(parts) if parts else ""


def _category_section(category: str, docs: list[dict], gaps_in_section: list[Gap], s) -> list:
    title = CATEGORY_DISPLAY.get(category, category)
    items = [Paragraph(f"{title} ({len(docs)})", s["h1"])]

    header = [
        Paragraph("<b>Bates</b>", s["cell_bold"]),
        Paragraph("<b>Document</b>", s["cell_bold"]),
        Paragraph("<b>Institution</b>", s["cell_bold"]),
        Paragraph("<b>Account Holder</b>", s["cell_bold"]),
        Paragraph("<b>Acct</b>", s["cell_bold"]),
        Paragraph("<b>Period</b>", s["cell_bold"]),
        Paragraph("<b>Pages</b>", s["cell_bold"]),
    ]
    data = [header]
    style_cmds: list[tuple] = []

    for i, d in enumerate(docs, start=1):
        bates = _bates_range(d)
        doc_label = DOC_TYPE_LABEL.get(d.get("document_category") or "other", "Document")
        if d.get("pay_type") and d.get("pay_type") != "regular":
            doc_label += f"  ({d['pay_type']})"
        if d.get("is_duplicate"):
            doc_label += "  [DUPLICATE]"
        inst = _clean_institution(d.get("institution")) or "—"
        holder = (d.get("account_holder") or "").strip() or "—"
        acct = d.get("account_number_last4")
        acct_disp = f"…{acct}" if acct else "—"
        period = _period_str(d)
        pages = str(d.get("page_count") or "—")

        row = [
            Paragraph(bates, s["cell"]),
            Paragraph(doc_label, s["cell"]),
            Paragraph(inst, s["cell"]),
            Paragraph(holder, s["cell"]),
            Paragraph(acct_disp, s["cell"]),
            Paragraph(period, s["cell"]),
            Paragraph(pages, s["cell"]),
        ]
        data.append(row)
        if d.get("is_duplicate") or d.get("requires_manual_review"):
            style_cmds.append(("BACKGROUND", (0, i), (-1, i), AMBER_BG))

    # Total width must fit a letter portrait page (~7.3" usable inside 0.6" margins).
    t = Table(data, colWidths=[
        0.9 * inch, 1.2 * inch, 1.3 * inch, 1.05 * inch, 0.65 * inch, 1.25 * inch, 0.6 * inch
    ], repeatRows=1)
    # Zebra striping: alternate white / very-light-grey rows so the eye tracks across columns.
    zebra = colors.HexColor("#F7F9FC")
    zebra_cmds = []
    for r in range(1, len(data)):
        if r % 2 == 1:
            zebra_cmds.append(("BACKGROUND", (0, r), (-1, r), zebra))
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("LINEBELOW", (0, 0), (-1, 0), 1, NAVY),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        *zebra_cmds,
        # Amber rows (duplicate / review) override zebra so they stay visible.
        *style_cmds,
    ]))
    items.append(t)

    if gaps_in_section:
        items.append(Spacer(1, 6))
        items.append(Paragraph("Gaps detected in this category", s["h2"]))
        items.append(_gap_table(gaps_in_section, s))
    items.append(Spacer(1, 12))
    return items


def _bates_range(d: dict) -> str:
    """Display 'X00001' if start==end, otherwise 'X00001 – X00006'."""
    start = d.get("bates_start", "")
    end = d.get("bates_end", "")
    if not start:
        return "—"
    if start == end or not end:
        return start
    return f"{start} – {end}"


def _gap_table(gaps: list[Gap], s) -> Table:
    header = [
        Paragraph("<b>Account / Item</b>", s["cell_bold"]),
        Paragraph("<b>Gap Type</b>", s["cell_bold"]),
        Paragraph("<b>Missing</b>", s["cell_bold"]),
        Paragraph("<b>Severity</b>", s["cell_bold"]),
    ]
    rows = [header]
    style_cmds = []
    for i, g in enumerate(gaps, start=1):
        sev_color = {"high": RED, "medium": colors.HexColor("#B7791F"), "low": GREEN}.get(g.severity, colors.black)
        rows.append([
            Paragraph(g.account_description, s["cell"]),
            Paragraph(g.gap_type.replace("_", " "), s["cell"]),
            Paragraph(g.missing_period, s["cell"]),
            Paragraph(f'<font color="{sev_color.hexval()}"><b>{g.severity.upper()}</b></font>', s["cell"]),
        ])
        style_cmds.append(("BACKGROUND", (0, i), (-1, i), AMBER_BG))

    t = Table(rows, colWidths=[2.5 * inch, 1.6 * inch, 2.2 * inch, 0.8 * inch], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        *style_cmds,
    ]))
    return t


def _distribution_section(matter: dict, production: dict, s) -> list:
    return [
        PageBreak(),
        Paragraph("Distribution Log", s["h1"]),
        _kv_table([
            ("Received From:",   production.get("producing_party", "")),
            ("Received On:",     _date_str(production.get("date_received"))),
            ("Delivered To:",    f'{matter.get("attorney_name","")} — {matter.get("firm_name","")}'),
            ("Delivered On:",    _date_str(production.get("date_delivered") or date.today())),
            ("Delivery Method:", production.get("delivery_method", "Secure download link (S3 pre-signed URL)")),
            ("Bundle Contents:", "Organized PDFs, Bates-stamped log, this inventory report"),
        ], s),
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _date_str(value: Any) -> str:
    """Render a date as MM/DD/YYYY. Accepts date, datetime, or 'YYYY-MM-DD' string."""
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


def _period_str(d: dict) -> str:
    """Render a statement period in numeric format.

      YYYY-MM-DD .. YYYY-MM-DD  ->  MM/DD/YYYY - MM/DD/YYYY  (collapsed if start==end)
      YYYY-MM    .. YYYY-MM     ->  MM/YYYY    or MM/YYYY - MM/YYYY
      tax_year only             ->  TY YYYY
    """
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
    return "—"


# Back-compat aliases for any older callers.
_ymd = _date_str
_ym = _date_str


def _footer(canvas_obj, doc):
    canvas_obj.saveState()
    canvas_obj.setFont("Helvetica", 8)
    canvas_obj.setFillColor(colors.grey)
    canvas_obj.drawCentredString(
        letter[0] / 2,
        0.4 * inch,
        f"FamDiscovery Inventory Report  •  Page {doc.page}",
    )
    canvas_obj.restoreState()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_report(
    matter: dict,
    production: dict,
    docs: list[dict],
    gaps: list[Gap],
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    s = _styles()

    doc_template = SimpleDocTemplate(
        str(out_path),
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.7 * inch,
        bottomMargin=0.7 * inch,
        title=f"{matter.get('client_name','')} Inventory Report",
        author="FamDiscovery",
    )

    story: list = []
    story.extend(_cover_page(matter, production, docs, gaps, s))

    # Group docs by category preserving section order; skip empty sections.
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for d in docs:
        by_cat[d.get("document_category") or "other"].append(d)

    # Build a lookup of gaps grouped by the category they likely belong to.
    gaps_by_section = _bucket_gaps_by_category(gaps)

    sections_emitted = 0
    for cat in SECTION_ORDER:
        if cat not in by_cat:
            continue
        cat_gaps = gaps_by_section.get(cat, [])
        story.extend(_category_section(cat, by_cat[cat], cat_gaps, s))
        sections_emitted += 1

    # Consolidated gaps summary.
    if gaps:
        story.append(PageBreak())
        story.append(Paragraph(f"Consolidated Gaps Summary ({len(gaps)})", s["h1"]))
        story.append(Paragraph(
            "All gaps detected across the production are listed below. Review with counsel "
            "to determine whether a meet-and-confer or supplemental discovery request is warranted.",
            s["body"],
        ))
        story.append(Spacer(1, 6))
        story.append(_gap_table(gaps, s))
    else:
        story.append(PageBreak())
        story.append(Paragraph("Consolidated Gaps Summary", s["h1"]))
        story.append(Paragraph(
            '<font color="#1A6B3A"><b>No gaps detected.</b></font> '
            "All expected document categories appear complete given the matter's "
            "date of marriage and date of separation.",
            s["body"],
        ))

    story.extend(_distribution_section(matter, production, s))

    doc_template.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return out_path


def _bucket_gaps_by_category(gaps: list[Gap]) -> dict[str, list[Gap]]:
    """Best-effort mapping of a gap's account_description to a section."""
    out: dict[str, list[Gap]] = defaultdict(list)
    for g in gaps:
        d = g.account_description.lower()
        if "bank" in d:
            out["bank_account"].append(g)
        elif "credit card" in d:
            out["credit_card"].append(g)
        elif "brokerage" in d or "investment" in d:
            out["investment_brokerage"].append(g)
        elif "401" in d:
            out["retirement_401k"].append(g)
        elif "ira" in d:
            out["retirement_ira"].append(g)
        elif "pension" in d:
            out["retirement_pension"].append(g)
        elif "mortgage" in d:
            out["mortgage_statement"].append(g)
        elif "heloc" in d:
            out["heloc"].append(g)
        elif "tax" in d or "schedule" in d.lower():
            out["tax_return_federal"].append(g)
        elif "pay stub" in d:
            out["pay_stub"].append(g)
        elif "retirement" in d:
            out["retirement_401k"].append(g)
    return out
