"""Gap detection — compare produced documents against expected coverage.

Public surface:
    detect_gaps(docs, date_of_marriage, date_of_separation) -> list[Gap]
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Iterable

REQUIRED_TAX_SCHEDULES = ["B", "C", "D", "E"]

# Categories with statement-period coverage that should span DOM through DOS.
STATEMENT_CATEGORIES = {
    "bank_account":         "Bank statements",
    "credit_card":          "Credit card statements",
    "investment_brokerage": "Brokerage statements",
    "retirement_401k":      "401(k) statements",
    "retirement_ira":       "IRA statements",
    "retirement_pension":   "Pension statements",
    "mortgage_statement":   "Mortgage statements",
    "heloc":                "HELOC statements",
}


@dataclass
class Gap:
    account_description: str
    gap_type: str           # missing_month, missing_year, missing_schedule, missing_document, etc.
    missing_period: str     # e.g. "2025-03" or "2024" or "Schedule B (TY2024)"
    severity: str           # high | medium | low

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class _AccountKey:
    category: str
    institution: str
    last4: str

    @property
    def label(self) -> str:
        bits = [self.institution or "Unknown institution"]
        if self.last4:
            bits.append(f"...{self.last4}")
        return " ".join(bits)


def _months_between(start: date, end: date) -> list[str]:
    """Return list of 'YYYY-MM' strings inclusive on both ends."""
    if end < start:
        return []
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            m = 1
            y += 1
    return out


def _doc_months(doc: dict[str, Any]) -> list[str]:
    """Expand a doc's [period_start, period_end] into its set of YYYY-MM months."""
    start = doc.get("statement_period_start")
    end = doc.get("statement_period_end") or start
    if not start:
        return []
    try:
        sy, sm = (int(x) for x in start.split("-")[:2])
        ey, em = (int(x) for x in end.split("-")[:2])
    except (ValueError, AttributeError):
        return []
    start_d = date(sy, sm, 1)
    end_d = date(ey, em, calendar.monthrange(ey, em)[1])
    return _months_between(start_d, end_d)


def _group_accounts(docs: list[dict[str, Any]], categories: Iterable[str]) -> dict[_AccountKey, list[dict]]:
    cats = set(categories)
    out: dict[_AccountKey, list[dict]] = defaultdict(list)
    for doc in docs:
        if doc.get("document_category") not in cats:
            continue
        if doc.get("is_duplicate"):
            continue
        key = _AccountKey(
            category=doc["document_category"],
            institution=(doc.get("institution") or "").strip(),
            last4=(doc.get("account_number_last4") or "").strip(),
        )
        out[key].append(doc)
    return out


def _severity_for_window(missing: int, total: int) -> str:
    if total == 0:
        return "low"
    ratio = missing / total
    if ratio >= 0.5:
        return "high"
    if ratio >= 0.2:
        return "medium"
    return "low"


def _detect_statement_gaps(
    docs: list[dict[str, Any]], coverage_start: date, coverage_end: date,
) -> list[Gap]:
    expected = set(_months_between(coverage_start, coverage_end))
    gaps: list[Gap] = []
    by_account = _group_accounts(docs, STATEMENT_CATEGORIES.keys())

    for key, account_docs in by_account.items():
        produced = set()
        for d in account_docs:
            produced.update(_doc_months(d))
        missing = sorted(expected - produced)
        if not missing:
            continue
        label = f"{STATEMENT_CATEGORIES[key.category]} — {key.label}"
        sev = _severity_for_window(len(missing), len(expected))
        # Collapse runs of consecutive months into ranges for readability.
        for start_m, end_m in _runs(missing):
            period = start_m if start_m == end_m else f"{start_m} through {end_m}"
            gaps.append(Gap(
                account_description=label,
                gap_type="missing_statement_period",
                missing_period=period,
                severity=sev,
            ))
    return gaps


def _runs(months: list[str]) -> list[tuple[str, str]]:
    """['2024-01','2024-02','2024-04'] -> [('2024-01','2024-02'),('2024-04','2024-04')]"""
    if not months:
        return []
    runs: list[tuple[str, str]] = []
    start = prev = months[0]
    for m in months[1:]:
        if _next_month(prev) == m:
            prev = m
            continue
        runs.append((start, prev))
        start = prev = m
    runs.append((start, prev))
    return runs


def _next_month(ym: str) -> str:
    y, m = (int(x) for x in ym.split("-"))
    m += 1
    if m == 13:
        m = 1
        y += 1
    return f"{y:04d}-{m:02d}"


def _detect_tax_gaps(docs: list[dict[str, Any]], coverage_end: date) -> list[Gap]:
    """Last 3 tax years through (coverage_end year - 1) should be present; check schedules."""
    last_year = coverage_end.year - 1
    expected_years = list(range(last_year - 2, last_year + 1))

    federal_by_year: dict[int, dict] = {}
    for d in docs:
        if d.get("document_category") != "tax_return_federal" or d.get("is_duplicate"):
            continue
        ty = d.get("tax_year")
        if isinstance(ty, int):
            federal_by_year.setdefault(ty, d)

    gaps: list[Gap] = []
    for y in expected_years:
        if y not in federal_by_year:
            gaps.append(Gap(
                account_description="Federal tax return (Form 1040)",
                gap_type="missing_tax_year",
                missing_period=f"TY{y}",
                severity="high",
            ))
            continue
        schedules = set(s.upper() for s in federal_by_year[y].get("schedules_present") or [])
        for s in REQUIRED_TAX_SCHEDULES:
            if s not in schedules:
                gaps.append(Gap(
                    account_description=f"Federal tax return TY{y}",
                    gap_type="missing_tax_schedule",
                    missing_period=f"Schedule {s}",
                    severity="medium",
                ))
    return gaps


def _detect_paystub_gaps(docs: list[dict[str, Any]], coverage_end: date) -> list[Gap]:
    """Last 12 consecutive months ending at coverage_end month should be present."""
    end = date(coverage_end.year, coverage_end.month, 1)
    start_month = end.month - 11
    start_year = end.year
    while start_month <= 0:
        start_month += 12
        start_year -= 1
    expected = set(_months_between(date(start_year, start_month, 1), end))

    produced = set()
    for d in docs:
        if d.get("document_category") != "pay_stub" or d.get("is_duplicate"):
            continue
        produced.update(_doc_months(d))

    missing = sorted(expected - produced)
    if not missing:
        return []
    sev = _severity_for_window(len(missing), len(expected))
    gaps = []
    for start_m, end_m in _runs(missing):
        period = start_m if start_m == end_m else f"{start_m} through {end_m}"
        gaps.append(Gap(
            account_description="Pay stubs (12-month trailing window)",
            gap_type="missing_paystub_period",
            missing_period=period,
            severity=sev,
        ))
    return gaps


def _detect_retirement_plan_doc(docs: list[dict[str, Any]]) -> list[Gap]:
    """Flag missing Summary Plan Document for any retirement account in the production.

    We don't currently classify SPDs separately, so this is heuristic: if any
    retirement statements exist, recommend confirming SPD was produced.
    """
    has_retirement = any(
        d.get("document_category", "").startswith("retirement_") and not d.get("is_duplicate")
        for d in docs
    )
    if not has_retirement:
        return []
    return [Gap(
        account_description="Retirement plan(s)",
        gap_type="missing_summary_plan_document",
        missing_period="Summary Plan Document (SPD) not located in production",
        severity="medium",
    )]


def detect_gaps(
    docs: list[dict[str, Any]],
    coverage_start: date | None = None,
    coverage_end: date | None = None,
) -> list[Gap]:
    """Detect gaps in the produced document set.

    coverage_start / coverage_end define the period the Request for Production
    asked for (commonly 3–5 years, sometimes back to DOM). If neither is
    supplied, gap detection is skipped and an empty list is returned — the
    inventory is the primary deliverable; gap detection is a value-add.
    """
    if coverage_start is None and coverage_end is None:
        return []
    # If only one bound is supplied, infer the other from a sensible default.
    if coverage_end is None:
        coverage_end = date.today()
    if coverage_start is None:
        # Default to 5 years back from coverage_end.
        coverage_start = date(coverage_end.year - 5, coverage_end.month, 1)

    gaps: list[Gap] = []
    gaps.extend(_detect_statement_gaps(docs, coverage_start, coverage_end))
    gaps.extend(_detect_tax_gaps(docs, coverage_end))
    gaps.extend(_detect_paystub_gaps(docs, coverage_end))
    gaps.extend(_detect_retirement_plan_doc(docs))
    return gaps
