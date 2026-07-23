"""Synthetic test-document generator for FamDiscovery.

Produces realistic-looking but ENTIRELY FICTIONAL financial PDFs across every
document_category the extractor knows about. Institutions, names, account
numbers, amounts, and dates are randomly generated and never correspond to
real entities or persons.

Usage:
    .venv\\Scripts\\python.exe -m scripts.generate_test_docs \\
        --output test_samples \\
        --bank-statements 60 \\
        --credit-cards 24 \\
        --brokerage 24 \\
        --retirement 18 \\
        --pay-stubs 60 \\
        --w2 6 \\
        --1099 12 \\
        --mortgage 12 \\
        --tax-returns 6 \\
        --seed 42

Or just:
    .venv\\Scripts\\python.exe -m scripts.generate_test_docs --preset 300

which produces a balanced 300-document set covering all categories.
"""
from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from faker import Faker
from pypdf import PdfReader, PdfWriter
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


# ---------------------------------------------------------------------------
# Fictional institutions
# ---------------------------------------------------------------------------

@dataclass
class Institution:
    name: str
    short: str          # short token used in filenames
    primary_hex: str    # header color
    accent_hex: str
    font: str           # ReportLab built-in font family
    tagline: str
    style: str          # layout variant: "classic" | "modern" | "minimal"


BANKS = [
    Institution("First Meridian Bank",            "FMB",   "0B3D5C", "F4B400", "Helvetica",      "Member FDIC",                "classic"),
    Institution("Pacific Coast Federal Credit Union", "PCFCU", "1A6B3A", "8FBF6E", "Helvetica",      "Federally insured by NCUA",  "modern"),
    Institution("Heritage Trust & Savings",       "HTS",   "5C2D1A", "C49A6C", "Times-Roman",    "Established 1908",           "classic"),
    Institution("Summit Peak National Bank",      "SPNB",  "1F2A44", "E8A33D", "Helvetica",      "Banking for life",           "modern"),
    Institution("Sentinel Community Bank",        "SCB",   "2E7D32", "B0BEC5", "Helvetica",      "Local. Trusted. Yours.",     "minimal"),
]

CREDIT_CARD_ISSUERS = [
    Institution("Aurora Visa Signature",          "AVS",   "1A2744", "D4AF37", "Helvetica",      "World of Rewards",           "modern"),
    Institution("Sentinel Platinum Mastercard",   "SPM",   "455A64", "ECEFF1", "Helvetica",      "Statement of activity",      "minimal"),
    Institution("Pinnacle Rewards Card",          "PRC",   "B71C1C", "FFC107", "Helvetica",      "Cashback every purchase",    "classic"),
]

BROKERAGES = [
    Institution("Cascadia Investment Group",      "CIG",   "0D47A1", "FFAB00", "Helvetica",      "Wealth Management",          "modern"),
    Institution("Cornerstone Capital Advisors",   "CCA",   "1B5E20", "AED581", "Times-Roman",    "Building lasting wealth",    "classic"),
    Institution("Apex Securities LLC",            "APX",   "263238", "FF6F00", "Helvetica",      "Brokerage account statement", "minimal"),
]

RETIREMENT = [
    Institution("Helios Retirement Services",     "HRS",   "311B92", "FFC107", "Helvetica",      "401(k) Plan Statement",      "modern"),
    Institution("Vanguard Heritage Funds",        "VHF",   "C62828", "FAFAFA", "Times-Roman",    "Traditional IRA Statement",  "classic"),
    Institution("Atlas Pension Trust",            "APT",   "37474F", "B0BEC5", "Helvetica",      "Defined Benefit Plan",       "minimal"),
]

EMPLOYERS = [
    Institution("Apex Innovations Inc.",          "AII",   "1565C0", "FFFFFF", "Helvetica",      "Earnings Statement",         "modern"),
    Institution("Helios Energy Corp",             "HEC",   "E65100", "FFFFFF", "Helvetica",      "Pay Stub",                   "modern"),
    Institution("Cascade Software Group LLC",     "CSG",   "00695C", "FFFFFF", "Helvetica",      "Statement of Earnings",      "minimal"),
]

MORTGAGE_LENDERS = [
    Institution("Bay Crest Mortgage Co.",         "BCM",   "1A5276", "F39C12", "Helvetica",      "Mortgage Statement",         "classic"),
    Institution("Highland Home Lending",          "HHL",   "27AE60", "ECF0F1", "Helvetica",      "Account Activity",           "modern"),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fake() -> Faker:
    return Faker("en_US")


# ReportLab built-in font names: family + bold variant.
_FONT_BOLD = {
    "Helvetica":   "Helvetica-Bold",
    "Times-Roman": "Times-Bold",
    "Courier":     "Courier-Bold",
}


def _bold(font: str) -> str:
    return _FONT_BOLD.get(font, "Helvetica-Bold")


def _money(amount: float) -> str:
    sign = "-" if amount < 0 else ""
    return f"{sign}${abs(amount):,.2f}"


def _styles(inst: Institution) -> dict:
    base = getSampleStyleSheet()
    primary = colors.HexColor(f"#{inst.primary_hex}")
    return {
        "h1": ParagraphStyle("h1", parent=base["Title"],
                             fontName=_bold(inst.font),
                             fontSize=18, leading=22, textColor=primary, alignment=0),
        "h2": ParagraphStyle("h2", parent=base["Heading2"],
                             fontName=inst.font, fontSize=11, leading=14, textColor=primary),
        "body": ParagraphStyle("body", parent=base["BodyText"],
                               fontName=inst.font, fontSize=9, leading=12),
        "small": ParagraphStyle("small", parent=base["BodyText"],
                                fontName=inst.font, fontSize=8, leading=10, textColor=colors.grey),
        "cell": ParagraphStyle("cell", parent=base["BodyText"],
                               fontName=inst.font, fontSize=8, leading=10),
        "cell_bold": ParagraphStyle("cellb", parent=base["BodyText"],
                                    fontName=_bold(inst.font),
                                    fontSize=8, leading=10),
    }


def _header_bar(inst: Institution, subtitle: str, s: dict) -> Table:
    primary = colors.HexColor(f"#{inst.primary_hex}")
    accent = colors.HexColor(f"#{inst.accent_hex}")
    text_color = colors.white if _is_dark(inst.primary_hex) else colors.black
    title_para = Paragraph(
        f'<font color="{text_color.hexval()}"><b>{inst.name}</b></font>',
        ParagraphStyle("hdr_title", fontName=_bold(inst.font), fontSize=16, leading=20),
    )
    sub_para = Paragraph(
        f'<font color="{text_color.hexval()}">{subtitle}</font>',
        ParagraphStyle("hdr_sub", fontName=inst.font, fontSize=10, leading=12),
    )
    tag_para = Paragraph(
        f'<font color="{text_color.hexval()}" size="8">{inst.tagline}</font>',
        ParagraphStyle("tag", fontName=inst.font, fontSize=8, leading=10),
    )
    t = Table(
        [[title_para, sub_para], ["", tag_para]],
        colWidths=[4.0 * inch, 3.0 * inch],
    )
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), primary),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBELOW", (0, -1), (-1, -1), 3, accent),
    ]))
    return t


def _is_dark(hex_color: str) -> bool:
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 140


def _kv_table(rows: list[tuple[str, str]], s: dict, width=3.5*inch) -> Table:
    data = [
        [Paragraph(f"<b>{k}</b>", s["cell_bold"]), Paragraph(v or "—", s["cell"])]
        for k, v in rows
    ]
    t = Table(data, colWidths=[1.4 * inch, width - 1.4 * inch])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


# Custom PDF metadata key that carries the generator's ground-truth
# classification. The offline demo extractor reads this back so the full
# pipeline can run without a live Claude API call. Real client PDFs never
# have it, so its absence is how demo_extractor tells synthetic from real.
TRUTH_METADATA_KEY = "/FamDiscoveryTruth"

# Every field the live extractor emits, so embedded truth is schema-identical
# to a Claude classification. Downstream code can't tell the two apart.
_TRUTH_DEFAULTS: dict = {
    "document_category": "other",
    "institution": None,
    "account_number_last4": None,
    "account_holder": None,
    "statement_period_start": None,
    "statement_period_end": None,
    "tax_year": None,
    "schedules_present": [],
    "account_opened_date": None,
    "check_number": None,
    "pay_type": None,
    "gross_amount": None,
    "confidence": "high",
    "requires_manual_review": False,
    "review_reason": None,
}


def _truth(**overrides) -> dict:
    """Build a ground-truth classification dict in the live extractor's schema."""
    record = dict(_TRUTH_DEFAULTS)
    record.update(overrides)
    return record


def _save(
    out_path: Path,
    story: list,
    inst: Institution | None = None,
    truth: dict | None = None,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(
        str(out_path),
        pagesize=letter,
        leftMargin=0.5 * inch,
        rightMargin=0.5 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
        title=out_path.stem,
        author="FamDiscovery Synthetic Generator",
    ).build(story)

    if truth is not None:
        _embed_truth(out_path, truth)


def _embed_truth(out_path: Path, truth: dict) -> None:
    """Re-open the built PDF and stash the ground-truth JSON in its metadata.

    Also stamps in the real page_count so the embedded record matches the file.
    """
    reader = PdfReader(str(out_path))
    writer = PdfWriter()
    writer.append(reader)
    record = dict(truth)
    record["page_count"] = len(reader.pages)
    existing = {k: v for k, v in (reader.metadata or {}).items()}
    existing[TRUTH_METADATA_KEY] = json.dumps(record, default=str)
    writer.add_metadata(existing)
    with open(out_path, "wb") as fh:
        writer.write(fh)


def _account_number() -> str:
    return f"{random.randint(1000000000, 9999999999)}"


def _last4(acct: str) -> str:
    return acct[-4:]


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _last_day_of_month(d: date) -> date:
    if d.month == 12:
        return d.replace(day=31)
    return d.replace(month=d.month + 1, day=1) - timedelta(days=1)


def _name(faker: Faker) -> str:
    return faker.name()


# ---------------------------------------------------------------------------
# Document generators — one per category
# ---------------------------------------------------------------------------

def gen_bank_statement(
    inst: Institution,
    holder: str,
    address: str,
    period_start: date,
    period_end: date,
    account: str,
    starting_balance: float,
    out_path: Path,
) -> None:
    s = _styles(inst)
    fake = _fake()

    # Generate ~10–40 transactions
    n_txn = random.randint(10, 40)
    balance = starting_balance
    transactions = []
    cur = period_start
    span_days = (period_end - period_start).days or 1
    for _ in range(n_txn):
        cur = period_start + timedelta(days=random.randint(0, span_days))
        is_deposit = random.random() < 0.3
        amount = round(random.uniform(15, 4500), 2) * (1 if is_deposit else -1)
        balance += amount
        desc_pool = [
            "POS PURCHASE", "ACH DEBIT", "ONLINE PMT", "ATM WITHDRAWAL",
            "DIRECT DEPOSIT", "WIRE TRANSFER IN", "CHECK #" + str(random.randint(100, 999)),
            "VENMO", "ZELLE TRANSFER", "MOBILE DEPOSIT", "INTEREST PAID",
            fake.company().upper(),
        ]
        transactions.append((cur, random.choice(desc_pool), amount, balance))

    transactions.sort(key=lambda t: t[0])

    story = [
        _header_bar(inst, "Checking Account Statement", s),
        Spacer(1, 14),
    ]

    info_left = _kv_table([
        ("Statement Period:", f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Account Number:",   f"****{_last4(account)}"),
        ("Account Type:",     "Personal Checking"),
    ], s)
    info_right = _kv_table([
        ("Account Holder:",   holder),
        ("Address:",          address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    # Summary
    deposits = sum(a for _, _, a, _ in transactions if a > 0)
    withdrawals = sum(a for _, _, a, _ in transactions if a < 0)
    summary_data = [
        [Paragraph("<b>Beginning Balance</b>", s["cell_bold"]), Paragraph(_money(starting_balance), s["cell"])],
        [Paragraph("Total Deposits", s["cell"]),   Paragraph(_money(deposits), s["cell"])],
        [Paragraph("Total Withdrawals", s["cell"]), Paragraph(_money(withdrawals), s["cell"])],
        [Paragraph("<b>Ending Balance</b>", s["cell_bold"]), Paragraph(_money(balance), s["cell_bold"])],
    ]
    summary = Table(summary_data, colWidths=[3.0 * inch, 1.3 * inch])
    summary.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(summary)
    story.append(Spacer(1, 14))

    # Transactions table
    header = [
        Paragraph("<b>Date</b>", s["cell_bold"]),
        Paragraph("<b>Description</b>", s["cell_bold"]),
        Paragraph("<b>Amount</b>", s["cell_bold"]),
        Paragraph("<b>Balance</b>", s["cell_bold"]),
    ]
    rows = [header]
    for d, desc, amt, bal in transactions:
        rows.append([
            Paragraph(d.strftime("%m/%d/%Y"), s["cell"]),
            Paragraph(desc, s["cell"]),
            Paragraph(_money(amt), s["cell"]),
            Paragraph(_money(bal), s["cell"]),
        ])
    txn_table = Table(rows, colWidths=[0.9 * inch, 3.6 * inch, 1.1 * inch, 1.1 * inch], repeatRows=1)
    txn_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{inst.primary_hex}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white if _is_dark(inst.primary_hex) else colors.black),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("ALIGN", (2, 0), (3, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(txn_table)
    story.append(Spacer(1, 18))
    story.append(Paragraph(
        f"Questions? Contact {inst.name} at 1-800-555-{random.randint(1000, 9999)}. "
        f"{inst.tagline}. This statement is for informational purposes only.",
        s["small"],
    ))
    _save(out_path, story, inst, truth=_truth(
        document_category="bank_account",
        institution=inst.name,
        account_number_last4=_last4(account),
        account_holder=holder,
        statement_period_start=f"{period_start:%Y-%m}",
        statement_period_end=f"{period_end:%Y-%m}",
    ))


def gen_credit_card_statement(
    inst: Institution,
    holder: str,
    address: str,
    period_start: date,
    period_end: date,
    account: str,
    out_path: Path,
) -> None:
    s = _styles(inst)
    fake = _fake()
    prev_balance = round(random.uniform(0, 4200), 2)
    payments = round(random.uniform(50, prev_balance) if prev_balance > 50 else 0, 2)
    purchases = round(random.uniform(120, 3500), 2)
    interest = round(random.uniform(0, 45), 2)
    new_balance = round(prev_balance - payments + purchases + interest, 2)
    credit_limit = random.choice([5000, 7500, 10000, 15000, 25000])

    story = [
        _header_bar(inst, "Credit Card Statement", s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Statement Period:", f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Account Number:",   f"****-****-****-{_last4(account)}"),
        ("Credit Limit:",     _money(credit_limit)),
        ("Available Credit:", _money(max(credit_limit - new_balance, 0))),
    ], s)
    info_right = _kv_table([
        ("Cardholder:",        holder),
        ("Address:",           address),
        ("Payment Due Date:",  (period_end + timedelta(days=25)).strftime("%m/%d/%Y")),
        ("Minimum Payment:",   _money(max(new_balance * 0.02, 25))),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    summary_data = [
        [Paragraph("<b>Previous Balance</b>", s["cell_bold"]),   Paragraph(_money(prev_balance), s["cell"])],
        [Paragraph("Payments / Credits", s["cell"]),             Paragraph(_money(-payments), s["cell"])],
        [Paragraph("Purchases", s["cell"]),                      Paragraph(_money(purchases), s["cell"])],
        [Paragraph("Interest Charged", s["cell"]),               Paragraph(_money(interest), s["cell"])],
        [Paragraph("<b>New Balance</b>", s["cell_bold"]),        Paragraph(_money(new_balance), s["cell_bold"])],
    ]
    summary = Table(summary_data, colWidths=[3.0 * inch, 1.3 * inch])
    summary.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
    ]))
    story.append(summary)
    story.append(Spacer(1, 12))

    # Transaction list
    n = random.randint(8, 22)
    merchants = [fake.company() for _ in range(n)]
    header = [
        Paragraph("<b>Date</b>", s["cell_bold"]),
        Paragraph("<b>Merchant</b>", s["cell_bold"]),
        Paragraph("<b>Category</b>", s["cell_bold"]),
        Paragraph("<b>Amount</b>", s["cell_bold"]),
    ]
    rows = [header]
    cats = ["Groceries", "Dining", "Travel", "Gas", "Utilities", "Online", "Subscription", "Healthcare", "Retail"]
    span = max((period_end - period_start).days, 1)
    for m in merchants:
        d = period_start + timedelta(days=random.randint(0, span))
        rows.append([
            Paragraph(d.strftime("%m/%d/%Y"), s["cell"]),
            Paragraph(m, s["cell"]),
            Paragraph(random.choice(cats), s["cell"]),
            Paragraph(_money(round(random.uniform(8, 480), 2)), s["cell"]),
        ])
    t = Table(rows, colWidths=[0.9 * inch, 3.3 * inch, 1.2 * inch, 1.1 * inch], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{inst.primary_hex}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white if _is_dark(inst.primary_hex) else colors.black),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("ALIGN", (3, 0), (3, -1), "RIGHT"),
    ]))
    story.append(t)
    _save(out_path, story, inst, truth=_truth(
        document_category="credit_card",
        institution=inst.name,
        account_number_last4=_last4(account),
        account_holder=holder,
        statement_period_start=f"{period_start:%Y-%m}",
        statement_period_end=f"{period_end:%Y-%m}",
    ))


def gen_brokerage_statement(
    inst: Institution,
    holder: str,
    address: str,
    period_start: date,
    period_end: date,
    account: str,
    out_path: Path,
) -> None:
    s = _styles(inst)
    fake = _fake()
    story = [
        _header_bar(inst, "Brokerage Account Statement", s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Statement Period:", f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Account Number:",   f"****-{_last4(account)}"),
        ("Account Type:",     random.choice(["Individual Brokerage", "Joint Brokerage", "Roth IRA"])),
    ], s)
    info_right = _kv_table([
        ("Account Holder:",   holder),
        ("Address:",          address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    # Holdings
    tickers = [("AAPL", "Apple Inc."), ("MSFT", "Microsoft Corp."), ("GOOGL", "Alphabet Inc."),
               ("AMZN", "Amazon.com Inc."), ("NVDA", "NVIDIA Corp."), ("VTI", "Vanguard Total Stock"),
               ("VOO", "Vanguard S&P 500"), ("BND", "Vanguard Total Bond"), ("META", "Meta Platforms")]
    picks = random.sample(tickers, k=random.randint(4, 8))
    header = [
        Paragraph("<b>Symbol</b>", s["cell_bold"]),
        Paragraph("<b>Security</b>", s["cell_bold"]),
        Paragraph("<b>Shares</b>", s["cell_bold"]),
        Paragraph("<b>Price</b>", s["cell_bold"]),
        Paragraph("<b>Market Value</b>", s["cell_bold"]),
    ]
    rows = [header]
    total_value = 0.0
    for sym, name in picks:
        shares = round(random.uniform(2, 400), 4)
        price = round(random.uniform(50, 500), 2)
        value = round(shares * price, 2)
        total_value += value
        rows.append([
            Paragraph(sym, s["cell_bold"]),
            Paragraph(name, s["cell"]),
            Paragraph(f"{shares:,.4f}", s["cell"]),
            Paragraph(_money(price), s["cell"]),
            Paragraph(_money(value), s["cell"]),
        ])
    rows.append([
        Paragraph("", s["cell"]),
        Paragraph("<b>Total Account Value</b>", s["cell_bold"]),
        Paragraph("", s["cell"]),
        Paragraph("", s["cell"]),
        Paragraph(_money(total_value), s["cell_bold"]),
    ])
    t = Table(rows, colWidths=[0.7 * inch, 2.4 * inch, 1.0 * inch, 1.0 * inch, 1.4 * inch], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{inst.primary_hex}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white if _is_dark(inst.primary_hex) else colors.black),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
    ]))
    story.append(t)
    _save(out_path, story, inst, truth=_truth(
        document_category="investment_brokerage",
        institution=inst.name,
        account_number_last4=_last4(account),
        account_holder=holder,
        statement_period_start=f"{period_start:%Y-%m}",
        statement_period_end=f"{period_end:%Y-%m}",
    ))


def gen_retirement_statement(
    inst: Institution,
    holder: str,
    address: str,
    period_start: date,
    period_end: date,
    account: str,
    plan_type: str,        # "401k" | "IRA" | "Pension"
    out_path: Path,
) -> None:
    s = _styles(inst)
    subtitle = {
        "401k": "401(k) Plan Statement",
        "IRA":  "Traditional IRA Statement",
        "Pension": "Defined Benefit Pension Statement",
    }[plan_type]
    story = [
        _header_bar(inst, subtitle, s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Statement Period:", f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Plan / Account #:", f"****{_last4(account)}"),
        ("Plan Type:",        plan_type),
    ], s)
    info_right = _kv_table([
        ("Participant:",      holder),
        ("Address:",          address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    beg = round(random.uniform(40000, 700000), 2)
    contrib = round(random.uniform(0, 8000), 2)
    gain = round(beg * random.uniform(-0.03, 0.06), 2)
    end = round(beg + contrib + gain, 2)

    rows = [
        [Paragraph("<b>Beginning Balance</b>", s["cell_bold"]), Paragraph(_money(beg), s["cell"])],
        [Paragraph("Contributions (Employee + Employer)", s["cell"]), Paragraph(_money(contrib), s["cell"])],
        [Paragraph("Investment Gain / (Loss)", s["cell"]), Paragraph(_money(gain), s["cell"])],
        [Paragraph("<b>Ending Balance</b>", s["cell_bold"]), Paragraph(_money(end), s["cell_bold"])],
    ]
    t = Table(rows, colWidths=[4.0 * inch, 1.6 * inch])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
    ]))
    story.append(t)
    story.append(Spacer(1, 14))
    story.append(Paragraph(
        "Allocations: U.S. Large Cap 45%, International 18%, Bonds 22%, "
        "Target-Date Fund 15%. Vesting schedule applies to employer contributions.",
        s["small"],
    ))
    _retirement_category = {
        "401k": "retirement_401k",
        "IRA": "retirement_ira",
        "Pension": "retirement_pension",
    }[plan_type]
    _save(out_path, story, inst, truth=_truth(
        document_category=_retirement_category,
        institution=inst.name,
        account_number_last4=_last4(account),
        account_holder=holder,
        statement_period_start=f"{period_start:%Y-%m}",
        statement_period_end=f"{period_end:%Y-%m}",
    ))


def gen_pay_stub(
    employer: Institution,
    employee: str,
    address: str,
    period_start: date,
    period_end: date,
    pay_date: date,
    deposit_account: str,
    pay_type: str,        # "regular" | "RSU" | "bonus"
    check_number: str,
    out_path: Path,
) -> None:
    s = _styles(employer)
    gross = {
        "regular": round(random.uniform(3500, 9500), 2),
        "RSU":     round(random.uniform(8000, 60000), 2),
        "bonus":   round(random.uniform(2000, 20000), 2),
    }[pay_type]
    fed_tax = round(gross * 0.22, 2)
    state_tax = round(gross * 0.085, 2)
    ssn_tax = round(gross * 0.062, 2)
    medicare = round(gross * 0.0145, 2)
    health = 250.00 if pay_type == "regular" else 0
    retire_401k = round(gross * (0.06 if pay_type == "regular" else 0), 2)
    net = round(gross - fed_tax - state_tax - ssn_tax - medicare - health - retire_401k, 2)

    subtitle = f"{employer.tagline} — {pay_type.upper()} Pay"
    story = [
        _header_bar(employer, subtitle, s),
        Spacer(1, 12),
    ]
    info_left = _kv_table([
        ("Pay Period:",       f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Pay Date:",         pay_date.strftime("%m/%d/%Y")),
        ("Pay Type:",         pay_type.upper()),
        ("Check Number:",     check_number),
    ], s)
    info_right = _kv_table([
        ("Employee:",         employee),
        ("Address:",          address),
        ("Direct Deposit to:", f"****{_last4(deposit_account)}"),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 12))

    earnings = [
        [Paragraph("<b>Earnings</b>", s["cell_bold"]), Paragraph("<b>Hours</b>", s["cell_bold"]),
         Paragraph("<b>Rate</b>", s["cell_bold"]), Paragraph("<b>Amount</b>", s["cell_bold"])],
    ]
    if pay_type == "regular":
        hours = 80
        rate = round(gross / hours, 2)
        earnings.append([Paragraph("Regular", s["cell"]), Paragraph(f"{hours}", s["cell"]),
                         Paragraph(_money(rate), s["cell"]), Paragraph(_money(gross), s["cell"])])
    elif pay_type == "RSU":
        earnings.append([Paragraph("RSU Vesting", s["cell"]), Paragraph("—", s["cell"]),
                         Paragraph("—", s["cell"]), Paragraph(_money(gross), s["cell"])])
    else:
        earnings.append([Paragraph("Annual Bonus", s["cell"]), Paragraph("—", s["cell"]),
                         Paragraph("—", s["cell"]), Paragraph(_money(gross), s["cell"])])
    earnings.append([Paragraph("<b>Gross Pay</b>", s["cell_bold"]), Paragraph("", s["cell"]),
                     Paragraph("", s["cell"]), Paragraph(_money(gross), s["cell_bold"])])
    et = Table(earnings, colWidths=[2.5*inch, 0.9*inch, 1.2*inch, 1.4*inch])
    et.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{employer.primary_hex}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
    ]))
    story.append(et)
    story.append(Spacer(1, 10))

    deductions = [
        [Paragraph("<b>Deductions</b>", s["cell_bold"]), Paragraph("<b>This Period</b>", s["cell_bold"])],
        [Paragraph("Federal Income Tax", s["cell"]), Paragraph(_money(fed_tax), s["cell"])],
        [Paragraph("CA State Income Tax", s["cell"]), Paragraph(_money(state_tax), s["cell"])],
        [Paragraph("Social Security", s["cell"]), Paragraph(_money(ssn_tax), s["cell"])],
        [Paragraph("Medicare", s["cell"]), Paragraph(_money(medicare), s["cell"])],
    ]
    if health:
        deductions.append([Paragraph("Health Insurance", s["cell"]), Paragraph(_money(health), s["cell"])])
    if retire_401k:
        deductions.append([Paragraph("401(k) Contribution", s["cell"]), Paragraph(_money(retire_401k), s["cell"])])
    deductions.append([Paragraph("<b>Net Pay (Direct Deposit)</b>", s["cell_bold"]),
                       Paragraph(_money(net), s["cell_bold"])])
    dt = Table(deductions, colWidths=[4.6*inch, 1.4*inch])
    dt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{employer.primary_hex}")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F2F2")),
    ]))
    story.append(dt)
    _save(out_path, story, employer, truth=_truth(
        document_category="pay_stub",
        institution=employer.name,
        account_number_last4=_last4(deposit_account),
        account_holder=employee,
        statement_period_start=period_start.isoformat(),
        statement_period_end=period_end.isoformat(),
        check_number=check_number,
        pay_type=pay_type,
        gross_amount=f"{gross:.2f}",
    ))


def gen_w2(
    employer: Institution,
    employee: str,
    address: str,
    tax_year: int,
    ssn_last4: str,
    out_path: Path,
) -> None:
    s = _styles(employer)
    wages = round(random.uniform(40000, 280000), 2)
    fed_wh = round(wages * 0.20, 2)
    ssn_wages = min(wages, 168600)
    ssn_tax = round(ssn_wages * 0.062, 2)
    medicare_wages = wages
    medicare_tax = round(medicare_wages * 0.0145, 2)
    state_wages = wages
    state_tax = round(wages * 0.082, 2)

    story = [
        _header_bar(employer, f"Form W-2  Wage and Tax Statement  •  Tax Year {tax_year}", s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Employer:",     employer.name),
        ("EIN:",          f"{random.randint(10,99)}-{random.randint(1000000,9999999)}"),
        ("Employer Addr:", f"{random.randint(100,9999)} Corporate Way, San Jose, CA 95110"),
    ], s)
    info_right = _kv_table([
        ("Employee:",     employee),
        ("SSN:",          f"XXX-XX-{ssn_last4}"),
        ("Address:",      address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 12))

    boxes = [
        ("Box 1 — Wages, tips, other compensation", _money(wages)),
        ("Box 2 — Federal income tax withheld",     _money(fed_wh)),
        ("Box 3 — Social Security wages",           _money(ssn_wages)),
        ("Box 4 — Social Security tax withheld",    _money(ssn_tax)),
        ("Box 5 — Medicare wages and tips",         _money(medicare_wages)),
        ("Box 6 — Medicare tax withheld",           _money(medicare_tax)),
        ("Box 16 — State wages, tips, etc.",        _money(state_wages)),
        ("Box 17 — State income tax",               _money(state_tax)),
        ("Box 15 — State",                          "CA"),
    ]
    rows = [[Paragraph(f"<b>{label}</b>", s["cell_bold"]), Paragraph(value, s["cell"])] for label, value in boxes]
    t = Table(rows, colWidths=[4.5 * inch, 1.6 * inch])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F8F8F8")]),
    ]))
    story.append(t)
    _save(out_path, story, employer, truth=_truth(
        document_category="w2",
        institution=employer.name,
        account_holder=employee,
        tax_year=int(tax_year),
    ))


def gen_1099(
    payer: Institution,
    recipient: str,
    address: str,
    tax_year: int,
    form_type: str,    # "INT" | "DIV" | "NEC"
    out_path: Path,
) -> None:
    s = _styles(payer)
    amount = {
        "INT": round(random.uniform(50, 2200), 2),
        "DIV": round(random.uniform(120, 9500), 2),
        "NEC": round(random.uniform(800, 45000), 2),
    }[form_type]
    title = f"Form 1099-{form_type}  •  Tax Year {tax_year}"
    story = [
        _header_bar(payer, title, s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Payer:",        payer.name),
        ("Payer TIN:",    f"{random.randint(10,99)}-{random.randint(1000000,9999999)}"),
    ], s)
    info_right = _kv_table([
        ("Recipient:",    recipient),
        ("Recipient Addr:", address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    box_label = {
        "INT": "Box 1 — Interest Income",
        "DIV": "Box 1a — Total Ordinary Dividends",
        "NEC": "Box 1 — Nonemployee Compensation",
    }[form_type]

    rows = [
        [Paragraph(f"<b>{box_label}</b>", s["cell_bold"]), Paragraph(_money(amount), s["cell_bold"])],
        [Paragraph("Federal income tax withheld", s["cell"]), Paragraph(_money(round(amount * 0.10, 2)), s["cell"])],
    ]
    t = Table(rows, colWidths=[4.5*inch, 1.6*inch])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
    ]))
    story.append(t)
    _save(out_path, story, payer, truth=_truth(
        document_category={"INT": "1099_int", "DIV": "1099_div", "NEC": "1099_nec"}[form_type],
        institution=payer.name,
        account_holder=recipient,
        tax_year=int(tax_year),
    ))


def gen_mortgage_statement(
    lender: Institution,
    holder: str,
    address: str,
    period_start: date,
    period_end: date,
    loan_number: str,
    out_path: Path,
) -> None:
    s = _styles(lender)
    principal_balance = round(random.uniform(180000, 980000), 2)
    payment = round(random.uniform(1800, 6500), 2)
    interest = round(principal_balance * 0.066 / 12, 2)
    principal_paid = round(payment - interest, 2)
    escrow = round(payment * 0.20, 2)
    story = [
        _header_bar(lender, "Mortgage Statement", s),
        Spacer(1, 14),
    ]
    info_left = _kv_table([
        ("Statement Period:", f"{period_start.strftime('%m/%d/%Y')}  to  {period_end.strftime('%m/%d/%Y')}"),
        ("Loan Number:",      f"****{_last4(loan_number)}"),
        ("Property Type:",    "Primary Residence"),
    ], s)
    info_right = _kv_table([
        ("Borrower:",         holder),
        ("Property Address:", address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5 * inch, 3.7 * inch]))
    story.append(Spacer(1, 14))

    rows = [
        [Paragraph("<b>Outstanding Principal</b>", s["cell_bold"]), Paragraph(_money(principal_balance), s["cell"])],
        [Paragraph("Interest Rate", s["cell"]),                     Paragraph("6.625%", s["cell"])],
        [Paragraph("Monthly Payment", s["cell"]),                   Paragraph(_money(payment), s["cell"])],
        [Paragraph("  Principal", s["cell"]),                       Paragraph(_money(principal_paid), s["cell"])],
        [Paragraph("  Interest", s["cell"]),                        Paragraph(_money(interest), s["cell"])],
        [Paragraph("  Escrow (Tax/Insurance)", s["cell"]),          Paragraph(_money(escrow), s["cell"])],
        [Paragraph("<b>Next Payment Due</b>", s["cell_bold"]),      Paragraph((period_end + timedelta(days=30)).strftime("%m/%d/%Y"), s["cell_bold"])],
    ]
    t = Table(rows, colWidths=[4.5 * inch, 1.6 * inch])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
    ]))
    story.append(t)
    _save(out_path, story, lender, truth=_truth(
        document_category="mortgage_statement",
        institution=lender.name,
        account_number_last4=_last4(loan_number),
        account_holder=holder,
        statement_period_start=f"{period_start:%Y-%m}",
        statement_period_end=f"{period_end:%Y-%m}",
    ))


def gen_tax_return_federal(
    holder: str,
    spouse: str | None,
    address: str,
    tax_year: int,
    schedules: list[str],
    out_path: Path,
) -> None:
    """Multi-page synthetic Form 1040 + selected schedules."""
    fake_inst = Institution("Internal Revenue Service", "IRS", "0B5394", "FFE066",
                            "Helvetica", "Department of the Treasury", "classic")
    s = _styles(fake_inst)

    wages = round(random.uniform(75000, 360000), 2)
    interest = round(random.uniform(40, 6000), 2)
    dividends = round(random.uniform(100, 14000), 2)
    capital_gains = round(random.uniform(-3000, 22000), 2)
    business = round(random.uniform(0, 65000), 2)
    total_income = round(wages + interest + dividends + capital_gains + business, 2)
    agi = total_income
    standard_ded = 29200 if spouse else 14600
    taxable = max(agi - standard_ded, 0)
    fed_tax = round(taxable * 0.22, 2)
    withheld = round(wages * 0.20, 2)
    refund_or_owe = round(withheld - fed_tax, 2)

    story = [
        _header_bar(fake_inst, f"Form 1040  U.S. Individual Income Tax Return  •  {tax_year}", s),
        Spacer(1, 12),
    ]
    filing_status = "Married Filing Jointly" if spouse else "Single"
    info_left = _kv_table([
        ("Tax Year:",          str(tax_year)),
        ("Filing Status:",     filing_status),
        ("Schedules Filed:",   ", ".join(schedules) if schedules else "None"),
    ], s)
    info_right = _kv_table([
        ("Taxpayer:",   holder),
        ("Spouse:",     spouse or "—"),
        ("Address:",    address),
    ], s)
    story.append(Table([[info_left, info_right]], colWidths=[3.5*inch, 3.7*inch]))
    story.append(Spacer(1, 12))

    rows = [
        [Paragraph("<b>Line 1 — Wages, salaries, tips</b>", s["cell_bold"]), Paragraph(_money(wages), s["cell"])],
        [Paragraph("Line 2b — Taxable interest", s["cell"]), Paragraph(_money(interest), s["cell"])],
        [Paragraph("Line 3b — Ordinary dividends", s["cell"]), Paragraph(_money(dividends), s["cell"])],
        [Paragraph("Line 7 — Capital gain or (loss)", s["cell"]), Paragraph(_money(capital_gains), s["cell"])],
        [Paragraph("Line 8 — Other income (Schedule 1)", s["cell"]), Paragraph(_money(business), s["cell"])],
        [Paragraph("<b>Line 9 — Total income</b>", s["cell_bold"]), Paragraph(_money(total_income), s["cell_bold"])],
        [Paragraph("Line 11 — Adjusted gross income", s["cell"]), Paragraph(_money(agi), s["cell"])],
        [Paragraph("Line 12 — Standard deduction", s["cell"]), Paragraph(_money(standard_ded), s["cell"])],
        [Paragraph("<b>Line 15 — Taxable income</b>", s["cell_bold"]), Paragraph(_money(taxable), s["cell_bold"])],
        [Paragraph("Line 16 — Tax", s["cell"]), Paragraph(_money(fed_tax), s["cell"])],
        [Paragraph("Line 25a — Federal income tax withheld", s["cell"]), Paragraph(_money(withheld), s["cell"])],
        [Paragraph("<b>Line 34 — Refund / (Amount you owe)</b>", s["cell_bold"]),
         Paragraph(_money(refund_or_owe), s["cell_bold"])],
    ]
    t = Table(rows, colWidths=[5.0 * inch, 1.5 * inch])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F8F8F8")]),
    ]))
    story.append(t)

    # Add a page per schedule
    for sch in schedules:
        story.append(PageBreak())
        story.append(_header_bar(fake_inst, f"Schedule {sch}  •  Tax Year {tax_year}", s))
        story.append(Spacer(1, 12))
        body = {
            "B": "Schedule B — Interest and Ordinary Dividends. List of payers and amounts that contributed to Line 2b and Line 3b above.",
            "C": "Schedule C — Profit or Loss From Business (Sole Proprietorship). Gross receipts, expenses, and net profit.",
            "D": "Schedule D — Capital Gains and Losses. Summary of short-term and long-term capital gains/losses from sales of securities and other capital assets.",
            "E": "Schedule E — Supplemental Income and Loss. Rental real estate, royalties, partnerships, S corporations, trusts.",
            "1": "Schedule 1 — Additional Income and Adjustments to Income.",
            "2": "Schedule 2 — Additional Taxes.",
            "3": "Schedule 3 — Additional Credits and Payments.",
        }.get(sch, f"Schedule {sch} — supplementary detail.")
        story.append(Paragraph(body, s["body"]))
        story.append(Spacer(1, 12))
        # Dummy detail table
        detail = [[Paragraph(f"<b>Line</b>", s["cell_bold"]),
                   Paragraph("<b>Description</b>", s["cell_bold"]),
                   Paragraph("<b>Amount</b>", s["cell_bold"])]]
        for i in range(1, random.randint(5, 12)):
            detail.append([
                Paragraph(str(i), s["cell"]),
                Paragraph(f"Detail line item {i}", s["cell"]),
                Paragraph(_money(round(random.uniform(50, 5000), 2)), s["cell"]),
            ])
        d_t = Table(detail, colWidths=[0.6*inch, 4.4*inch, 1.5*inch], repeatRows=1)
        d_t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{fake_inst.primary_hex}")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#888888")),
            ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ]))
        story.append(d_t)

    _save(out_path, story, truth=_truth(
        document_category="tax_return_federal",
        institution="Internal Revenue Service",
        account_holder=holder,
        tax_year=int(tax_year),
        schedules_present=list(schedules),
    ))


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

@dataclass
class Persona:
    name: str
    spouse: str | None
    address: str
    ssn_last4: str
    accounts: dict[str, str]  # purpose -> account number


def _build_persona(
    faker: Faker,
    holder_name: str | None = None,
    spouse_name: str | None = None,
) -> Persona:
    # Explicit names let callers pin an obviously-fictional persona (used by the
    # demo); otherwise fall back to random Faker names.
    name = holder_name or faker.name()
    if spouse_name is not None:
        spouse = spouse_name
    else:
        spouse = faker.name() if random.random() < 0.7 else None
    address = f"{faker.street_address()}, {faker.city()}, CA {faker.postcode()}"
    return Persona(
        name=name,
        spouse=spouse,
        address=address,
        ssn_last4=f"{random.randint(1000, 9999)}",
        accounts={
            "checking":   _account_number(),
            "savings":    _account_number(),
            "credit":     _account_number(),
            "brokerage":  _account_number(),
            "ira":        _account_number(),
            "k401":       _account_number(),
            "mortgage":   _account_number(),
        },
    )


def generate_set(
    out_dir: Path,
    bank_statements: int,
    credit_cards: int,
    brokerage: int,
    retirement: int,
    pay_stubs: int,
    w2: int,
    nine99: int,
    mortgage: int,
    tax_returns: int,
    seed: int | None = None,
    holder_name: str | None = None,
    spouse_name: str | None = None,
) -> dict:
    if seed is not None:
        random.seed(seed)
        Faker.seed(seed)

    faker = _fake()
    persona = _build_persona(faker, holder_name=holder_name, spouse_name=spouse_name)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}

    # ---- Bank statements: distribute across multiple banks + multiple months
    today = date.today()
    month_window_start = _month_start(today.replace(year=today.year - 2))
    months_in_window = []
    cur = month_window_start
    while cur <= today:
        months_in_window.append(cur)
        nxt_month = cur.month + 1
        nxt_year = cur.year
        if nxt_month == 13:
            nxt_month = 1
            nxt_year += 1
        cur = date(nxt_year, nxt_month, 1)

    bank_picks = BANKS[:max(2, min(len(BANKS), 5))]
    for i in range(bank_statements):
        inst = bank_picks[i % len(bank_picks)]
        month = months_in_window[i % len(months_in_window)]
        period_end = _last_day_of_month(month)
        acct = persona.accounts["checking"] if i % 2 == 0 else persona.accounts["savings"]
        fname = f"{inst.short}_BankStmt_{_last4(acct)}_{month:%Y-%m}_{i:03d}.pdf"
        gen_bank_statement(inst, persona.name, persona.address, month, period_end,
                           acct, round(random.uniform(500, 25000), 2), out_dir / fname)
    counts["bank_statements"] = bank_statements

    # ---- Credit cards
    cc_picks = CREDIT_CARD_ISSUERS
    for i in range(credit_cards):
        inst = cc_picks[i % len(cc_picks)]
        month = months_in_window[i % len(months_in_window)]
        period_end = _last_day_of_month(month)
        fname = f"{inst.short}_CC_{_last4(persona.accounts['credit'])}_{month:%Y-%m}_{i:03d}.pdf"
        gen_credit_card_statement(inst, persona.name, persona.address, month, period_end,
                                  persona.accounts["credit"], out_dir / fname)
    counts["credit_cards"] = credit_cards

    # ---- Brokerage
    for i in range(brokerage):
        inst = BROKERAGES[i % len(BROKERAGES)]
        month = months_in_window[i % len(months_in_window)]
        period_end = _last_day_of_month(month)
        fname = f"{inst.short}_Brokerage_{_last4(persona.accounts['brokerage'])}_{month:%Y-%m}_{i:03d}.pdf"
        gen_brokerage_statement(inst, persona.name, persona.address, month, period_end,
                                persona.accounts["brokerage"], out_dir / fname)
    counts["brokerage"] = brokerage

    # ---- Retirement (mix of 401k / IRA / pension)
    plan_types = ["401k", "IRA", "Pension"]
    for i in range(retirement):
        inst = RETIREMENT[i % len(RETIREMENT)]
        plan = plan_types[i % len(plan_types)]
        month = months_in_window[i % len(months_in_window)]
        period_end = _last_day_of_month(month)
        acct = persona.accounts["k401"] if plan == "401k" else persona.accounts["ira"]
        fname = f"{inst.short}_{plan}_{_last4(acct)}_{month:%Y-%m}_{i:03d}.pdf"
        gen_retirement_statement(inst, persona.name, persona.address, month, period_end,
                                 acct, plan, out_dir / fname)
    counts["retirement"] = retirement

    # ---- Pay stubs (regular + occasional RSU + bonus)
    employer = EMPLOYERS[0]
    rsu_employer = EMPLOYERS[1]
    cur = today.replace(day=1)
    for i in range(pay_stubs):
        # Build bi-monthly stubs counting backwards from today
        weeks_back = i * 2
        period_end = today - timedelta(weeks=weeks_back)
        period_start = period_end - timedelta(days=13)
        pay_date = period_end + timedelta(days=3)
        flavor = "regular"
        emp = employer
        if i > 0 and i % 6 == 0:
            flavor = "RSU"; emp = rsu_employer
        elif i > 0 and i % 13 == 0:
            flavor = "bonus"; emp = employer
        check = f"{random.randint(100000, 999999)}"
        fname = f"{emp.short}_PayStub_{flavor}_{period_start:%Y%m%d}-{period_end:%Y%m%d}_{i:03d}.pdf"
        gen_pay_stub(emp, persona.name, persona.address, period_start, period_end, pay_date,
                     persona.accounts["checking"], flavor, check, out_dir / fname)
    counts["pay_stubs"] = pay_stubs

    # ---- W-2s (last 3 tax years × 1–2 employers)
    years = list(range(today.year - 3, today.year))
    w2_pairs = []
    for y in years:
        w2_pairs.append((employer, y))
        if random.random() < 0.4:
            w2_pairs.append((rsu_employer, y))
    for i in range(min(w2, len(w2_pairs))):
        emp, y = w2_pairs[i]
        fname = f"{emp.short}_W2_TY{y}_{i:03d}.pdf"
        gen_w2(emp, persona.name, persona.address, y, persona.ssn_last4, out_dir / fname)
    counts["w2"] = min(w2, len(w2_pairs))

    # ---- 1099s
    form_types = ["INT", "DIV", "NEC"]
    payer_pool = BANKS + BROKERAGES + EMPLOYERS
    for i in range(nine99):
        form_type = form_types[i % len(form_types)]
        payer = payer_pool[i % len(payer_pool)]
        ty = years[i % len(years)]
        fname = f"{payer.short}_1099{form_type}_TY{ty}_{i:03d}.pdf"
        gen_1099(payer, persona.name, persona.address, ty, form_type, out_dir / fname)
    counts["1099"] = nine99

    # ---- Mortgage statements
    for i in range(mortgage):
        inst = MORTGAGE_LENDERS[i % len(MORTGAGE_LENDERS)]
        month = months_in_window[i % len(months_in_window)]
        period_end = _last_day_of_month(month)
        fname = f"{inst.short}_Mortgage_{_last4(persona.accounts['mortgage'])}_{month:%Y-%m}_{i:03d}.pdf"
        gen_mortgage_statement(inst, persona.name, persona.address, month, period_end,
                               persona.accounts["mortgage"], out_dir / fname)
    counts["mortgage"] = mortgage

    # ---- Tax returns
    schedule_options = [["B"], ["B", "D"], ["B", "C", "D"], ["B", "C", "D", "E"]]
    for i in range(tax_returns):
        y = years[i % len(years)]
        schedules = schedule_options[i % len(schedule_options)]
        fname = f"IRS_Form1040_TY{y}_{i:03d}.pdf"
        gen_tax_return_federal(persona.name, persona.spouse, persona.address, y, schedules, out_dir / fname)
    counts["tax_returns"] = tax_returns

    return {"persona": persona.__dict__, "counts": counts, "output_dir": str(out_dir)}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

PRESETS = {
    50:  dict(bank_statements=12, credit_cards=6,  brokerage=6,  retirement=4, pay_stubs=12, w2=2,  nine99=4,  mortgage=2,  tax_returns=2),
    100: dict(bank_statements=24, credit_cards=12, brokerage=12, retirement=8, pay_stubs=24, w2=3,  nine99=8,  mortgage=4,  tax_returns=5),
    300: dict(bank_statements=72, credit_cards=36, brokerage=36, retirement=24, pay_stubs=72, w2=6, nine99=24, mortgage=12, tax_returns=18),
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", default="test_samples", type=Path)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--preset", type=int, choices=sorted(PRESETS.keys()),
                   help="Total target document count (50, 100, or 300)")

    p.add_argument("--bank-statements", type=int, default=None)
    p.add_argument("--credit-cards", type=int, default=None)
    p.add_argument("--brokerage", type=int, default=None)
    p.add_argument("--retirement", type=int, default=None)
    p.add_argument("--pay-stubs", type=int, default=None)
    p.add_argument("--w2", type=int, default=None)
    p.add_argument("--1099", dest="nine99", type=int, default=None)
    p.add_argument("--mortgage", type=int, default=None)
    p.add_argument("--tax-returns", type=int, default=None)

    args = p.parse_args()

    if args.preset:
        defaults = PRESETS[args.preset]
    else:
        defaults = PRESETS[50]

    overrides = {
        "bank_statements": args.bank_statements,
        "credit_cards":    args.credit_cards,
        "brokerage":       args.brokerage,
        "retirement":      args.retirement,
        "pay_stubs":       args.pay_stubs,
        "w2":              args.w2,
        "nine99":          args.nine99,
        "mortgage":        args.mortgage,
        "tax_returns":     args.tax_returns,
    }
    for k, v in overrides.items():
        if v is not None:
            defaults[k] = v

    print(f"Generating documents into: {args.output.resolve()}")
    print(f"Counts: {defaults}")
    print(f"Seed: {args.seed}")

    result = generate_set(out_dir=args.output, seed=args.seed, **defaults)

    total = sum(result["counts"].values())
    print(f"\nGenerated {total} documents:")
    for cat, n in result["counts"].items():
        print(f"  {cat:18} {n:4d}")
    print(f"\nDone. Files in: {args.output.resolve()}")


if __name__ == "__main__":
    main()
