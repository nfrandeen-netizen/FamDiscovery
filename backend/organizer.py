"""File renaming and folder organization.

Public surface:
    normalize_doc(doc)                          -> dict (in place)
    detect_duplicates(docs)                     -> list[dict]   (adds is_duplicate flag)
    rename_and_organize(docs, src_dir, out_dir) -> dict[original_filename -> new_path]
"""
from __future__ import annotations

import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

# Map each category to a top-level folder in the deliverable bundle.
CATEGORY_FOLDERS = {
    "bank_account":          "Bank_Accounts",
    "credit_card":           "Credit_Cards",
    "investment_brokerage":  "Investment_Brokerage",
    "retirement_401k":       "Retirement",
    "retirement_ira":        "Retirement",
    "retirement_pension":    "Retirement",
    "qdro_pension":          "Retirement",
    "tax_return_federal":    "Tax_Returns",
    "tax_return_state":      "Tax_Returns",
    "pay_stub":              "Pay_Stubs",
    "w2":                    "Tax_Returns",
    "1099_div":              "Tax_Returns",
    "1099_int":              "Tax_Returns",
    "1099_nec":              "Tax_Returns",
    "mortgage_statement":    "Real_Property",
    "heloc":                 "Real_Property",
    "deed":                  "Real_Property",
    "escrow":                "Real_Property",
    "appraisal":             "Real_Property",
    "business_schedule_c":   "Business_Documents",
    "business_k1":           "Business_Documents",
    "business_pl":           "Business_Documents",
    "life_insurance":        "Other",
    "other":                 "Other",
}

# Pretty doc-type for the filename.
CATEGORY_LABELS = {
    "bank_account":          "BankStmt",
    "credit_card":           "CreditCard",
    "investment_brokerage":  "Brokerage",
    "retirement_401k":       "401k",
    "retirement_ira":        "IRA",
    "retirement_pension":    "Pension",
    "qdro_pension":          "QDRO",
    "tax_return_federal":    "Form1040",
    "tax_return_state":      "StateTax",
    "pay_stub":              "PayStub",
    "w2":                    "W2",
    "1099_div":              "1099DIV",
    "1099_int":              "1099INT",
    "1099_nec":              "1099NEC",
    "mortgage_statement":    "Mortgage",
    "heloc":                 "HELOC",
    "deed":                  "Deed",
    "escrow":                "Escrow",
    "appraisal":             "Appraisal",
    "business_schedule_c":   "ScheduleC",
    "business_k1":           "K1",
    "business_pl":           "PnL",
    "life_insurance":        "LifeIns",
    "other":                 "Doc",
}

_MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_BAD_CHARS = re.compile(r"[^A-Za-z0-9._-]+")

# Acronyms preserved as uppercase when title-casing institution names.
_ACRONYMS = ["LLP", "LLC", "L.L.C.", "INC", "INC.", "NA", "N.A.", "CO", "FCU",
             "PA", "P.A.", "PC", "P.C.", "LP", "L.P.", "USA", "U.S.A."]


def clean_institution(name: str | None) -> str | None:
    """Normalize institution casing.

    All-caps input becomes title-case; mixed-case is preserved.
    Acronyms (LLP, LLC, FCU, ...) stay uppercase. Common joining words
    (and/of/the) are lowercased except at the very start.
    """
    if name is None:
        return None
    s = re.sub(r"\s+", " ", name).strip()
    if not s:
        return None
    letters = "".join(ch for ch in s if ch.isalpha())
    if letters and letters == letters.upper():
        s = s.title()
    for acro in _ACRONYMS:
        s = re.sub(rf"\b{re.escape(acro.title())}\b", acro, s, flags=re.IGNORECASE)
    s = re.sub(r"\bAnd\b", "and", s)
    s = re.sub(r"\bOf\b", "of", s)
    s = re.sub(r"\bThe\b(?!\s*$)", "the", s)
    if s:
        s = s[0].upper() + s[1:]
    return s


def _safe(token: str | None) -> str:
    """Filename-safe transform: ascii alnum + _.- only."""
    if not token:
        return ""
    return _BAD_CHARS.sub("", token.replace(" ", ""))


def _short_institution(name: str | None) -> str:
    """Map common institution names to short tokens; otherwise truncate/clean."""
    if not name:
        return "Unknown"
    n = name.upper()
    aliases = [
        ("BANK OF AMERICA", "BOA"),
        ("WELLS FARGO",     "WF"),
        ("JPMORGAN CHASE",  "Chase"),
        ("CHASE",           "Chase"),
        ("CITIBANK",        "Citi"),
        ("BAY FEDERAL",     "BayFCU"),
        ("HOOVER KREPELKA", "HooverKrep"),
        ("INTERNAL REVENUE SERVICE", "IRS"),
        ("DEPARTMENT OF THE TREASURY", "IRS"),
        ("FIDELITY",        "Fidelity"),
        ("VANGUARD",        "Vanguard"),
        ("CHARLES SCHWAB",  "Schwab"),
        ("E*TRADE",         "Etrade"),
        ("ETRADE",          "Etrade"),
    ]
    for needle, token in aliases:
        if needle in n:
            return token
    return _safe(name)[:20] or "Unknown"


def _format_period(doc: dict[str, Any]) -> str:
    start = doc.get("statement_period_start")
    end = doc.get("statement_period_end")
    year = doc.get("tax_year")
    if year and not start:
        return f"TY{year}"
    if start and end:
        return _format_range(start, end)
    if start:
        return _format_single(start)
    return "NoPeriod"


def _parse_ymd(s: str) -> tuple[int, int, int | None]:
    """'2026-03-16' -> (2026, 3, 16). '2026-03' -> (2026, 3, None). Raises on bad input."""
    parts = s.split("-")
    if len(parts) == 2:
        return int(parts[0]), int(parts[1]), None
    if len(parts) == 3:
        return int(parts[0]), int(parts[1]), int(parts[2])
    raise ValueError(s)


def _format_single(s: str) -> str:
    try:
        y, m, d = _parse_ymd(s)
    except ValueError:
        return _safe(s)
    if d is None:
        return f"{_MONTH_NAMES[m - 1]}{y}"
    return f"{_MONTH_NAMES[m - 1]}{d:02d}-{y}"


def _format_range(start: str, end: str) -> str:
    if start == end:
        return _format_single(start)
    try:
        sy, sm, sd = _parse_ymd(start)
        ey, em, ed = _parse_ymd(end)
    except ValueError:
        return f"{_safe(start)}-{_safe(end)}"

    # If neither side has day precision, render at month-year granularity.
    if sd is None and ed is None:
        if sy == ey and sm == em:
            return f"{_MONTH_NAMES[sm - 1]}{sy}"
        return f"{_MONTH_NAMES[sm - 1]}{sy}-{_MONTH_NAMES[em - 1]}{ey}"

    # With day precision, collapse same-month ranges to "Mon DD-DD YYYY".
    sd_str = f"{sd:02d}" if sd is not None else "01"
    ed_str = f"{ed:02d}" if ed is not None else "??"
    if sy == ey and sm == em:
        return f"{_MONTH_NAMES[sm - 1]}{sd_str}-{ed_str}-{sy}"
    return f"{_MONTH_NAMES[sm - 1]}{sd_str}-{sy}-{_MONTH_NAMES[em - 1]}{ed_str}-{ey}"


def _month_year(ym: str) -> str:
    """Back-compat wrapper retained for any older callers."""
    return _format_single(ym)


def normalize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Clean up extractor output in place: zero-pad last4, strip stray whitespace."""
    last4 = doc.get("account_number_last4")
    if last4 is not None:
        digits = re.sub(r"\D", "", str(last4))
        if digits:
            doc["account_number_last4"] = digits.zfill(4)[-4:]
        else:
            doc["account_number_last4"] = None

    inst = doc.get("institution")
    if isinstance(inst, str):
        doc["institution"] = clean_institution(inst)
    holder = doc.get("account_holder")
    if isinstance(holder, str):
        doc["account_holder"] = holder.strip() or None
    return doc


def _dup_key(doc: dict[str, Any]) -> tuple:
    return (
        doc.get("document_category"),
        (doc.get("institution") or "").lower(),
        doc.get("account_number_last4"),
        doc.get("statement_period_start"),
        doc.get("statement_period_end"),
        doc.get("tax_year"),
        doc.get("page_count"),
        # Check number distinguishes e.g. a regular pay stub from an RSU/bonus
        # stub issued for the same pay period — they share period and account
        # but have different check numbers, so they must not be flagged as dupes.
        doc.get("check_number"),
        doc.get("pay_type"),
    )


def detect_duplicates(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tag docs with is_duplicate=True after the first occurrence in each group."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for doc in docs:
        groups[_dup_key(doc)].append(doc)
    for group in groups.values():
        if len(group) > 1:
            for d in group[1:]:
                d["is_duplicate"] = True
                d["duplicate_of"] = group[0]["source_filename"]
        for d in group:
            d.setdefault("is_duplicate", False)
    return docs


def build_filename(doc: dict[str, Any]) -> str:
    inst = _short_institution(doc.get("institution"))
    doctype = CATEGORY_LABELS.get(doc.get("document_category") or "other", "Doc")
    last4 = doc.get("account_number_last4")
    period = _format_period(doc)
    bates_range = f"{doc.get('bates_start', '')}-{doc.get('bates_end', '')}"

    parts = [inst, doctype]
    if last4:
        parts.append(last4)
    parts.append(period)
    parts.append(bates_range)
    return "_".join(p for p in parts if p) + ".pdf"


def rename_and_organize(
    docs: list[dict[str, Any]],
    stamped_dir: Path,
    out_dir: Path,
) -> dict[str, Path]:
    """Copy each stamped PDF into out_dir/<Category_Folder>/<NewName.pdf>.

    Duplicates go under <Category_Folder>/_Duplicates/.
    Returns mapping {original_filename: final_path}.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, Path] = {}
    name_clash_counter: dict[str, int] = defaultdict(int)

    for doc in docs:
        category = doc.get("document_category") or "other"
        folder_name = CATEGORY_FOLDERS.get(category, "Other")
        target_folder = out_dir / folder_name
        if doc.get("is_duplicate"):
            target_folder = target_folder / "_Duplicates"
        target_folder.mkdir(parents=True, exist_ok=True)

        new_name = build_filename(doc)

        # Disambiguate if two different files would produce the same name.
        final_name = new_name
        if (target_folder / final_name).exists() or final_name in {p.name for p in target_folder.iterdir()}:
            name_clash_counter[new_name] += 1
            stem = Path(new_name).stem
            final_name = f"{stem}_v{name_clash_counter[new_name] + 1}.pdf"

        src = stamped_dir / doc["source_filename"]
        dest = target_folder / final_name
        shutil.copy2(src, dest)
        doc["renamed_filename"] = final_name
        doc["final_path"] = str(dest)
        mapping[doc["source_filename"]] = dest

    return mapping
