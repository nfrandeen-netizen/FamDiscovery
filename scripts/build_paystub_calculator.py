"""Build a modifiable, auto-calculating Pay Stub Calculator workbook.

Design goals (per user request):
  - Auto-calculation: gross, taxes, deductions and net pay all update from formulas.
  - Fully modifiable: earnings lines, deduction lines, tax rates and pay dates are
    editable input cells. Blank rows are provided so users can add their own items.
  - Handles the many variables across different pay stubs: hourly + flat earnings,
    editable tax rates, pre-tax and post-tax deductions, and YTD tracking.

Color convention (documented in the Instructions tab):
  - Blue text  = you type here (inputs)
  - Yellow fill= key cell to fill in
  - Black text = auto-calculated formula (do not overwrite)
"""

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter

# ---- Styling helpers -------------------------------------------------------
FONT = "Arial"
BLUE = "0000FF"      # input text
BLACK = "000000"     # formula text
WHITE = "FFFFFF"
GREEN = "008000"

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")   # dark blue band
SUBHEAD_FILL = PatternFill("solid", fgColor="D9E1F2")   # light blue section band
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")     # soft yellow for inputs
TOTAL_FILL = PatternFill("solid", fgColor="E2EFDA")     # light green for totals
NET_FILL = PatternFill("solid", fgColor="C6E0B4")       # stronger green for net pay

thin = Side(style="thin", color="BFBFBF")
med = Side(style="medium", color="808080")
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)

MONEY = '$#,##0.00;($#,##0.00);"-"'
PCT = '0.00%'
HRS = '#,##0.00;(#,##0.00);"-"'

def style_cell(c, *, bold=False, color=BLACK, size=10, fill=None, align=None,
               fmt=None, border=True, italic=False, wrap=False):
    c.font = Font(name=FONT, bold=bold, color=color, size=size, italic=italic)
    if fill:
        c.fill = fill
    if align:
        c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    else:
        c.alignment = Alignment(vertical="center", wrap_text=wrap)
    if fmt:
        c.number_format = fmt
    if border:
        c.border = BORDER
    return c


wb = Workbook()
# Force Excel/Sheets to recalculate every formula the moment the file is opened,
# so all values populate immediately without the user pressing anything.
wb.calculation.fullCalcOnLoad = True

# ===========================================================================
#  SHEET 1: PAY STUB CALCULATOR
# ===========================================================================
ws = wb.active
ws.title = "Pay Stub"
ws.sheet_view.showGridLines = False

# Column widths
widths = {"A": 30, "B": 12, "C": 12, "D": 14, "E": 15, "F": 15, "G": 15}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

r = 1
# --- Title band ---
ws.merge_cells(f"A{r}:G{r}")
style_cell(ws[f"A{r}"], bold=True, color=WHITE, size=16, fill=HEADER_FILL,
           align="center", border=False)
ws[f"A{r}"] = "PAY STUB CALCULATOR"
ws.row_dimensions[r].height = 26
r += 1
ws.merge_cells(f"A{r}:G{r}")
style_cell(ws[f"A{r}"], italic=True, color="595959", size=9, align="center", border=False)
ws[f"A{r}"] = "Yellow cells = type your values here  •  Black cells = auto-calculated (do not edit)  •  See the Instructions tab"
ws.row_dimensions[r].height = 16
r += 2

# --- Employer / Employee / Pay period info ---
def info_header(row, text):
    ws.merge_cells(f"A{row}:G{row}")
    style_cell(ws[f"A{row}"], bold=True, color=WHITE, size=11, fill=HEADER_FILL, align="left")
    ws[f"A{row}"] = text
    ws.row_dimensions[row].height = 20

info_header(r, "  EMPLOYEE & PAY PERIOD INFORMATION")
r += 1

# Two-column label/value info grid (label A, value B:C) and (label E, value F:G)
info_rows = [
    ("Employer / Company", "", "Employee Name", ""),
    ("Employee ID", "", "Pay Frequency (e.g. Weekly)", "Bi-Weekly"),
    ("Pay Date", "2026-08-14", "Pay Period Start", "2026-08-01"),
    ("Check / Deposit No.", "", "Pay Period End", "2026-08-14"),
]
for label_l, val_l, label_r, val_r in info_rows:
    style_cell(ws[f"A{r}"], bold=True, size=10, fill=SUBHEAD_FILL, align="left")
    ws[f"A{r}"] = label_l
    ws.merge_cells(f"B{r}:C{r}")
    style_cell(ws[f"B{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"B{r}"] = val_l
    # spacer col D
    style_cell(ws[f"D{r}"], border=False)
    style_cell(ws[f"E{r}"], bold=True, size=10, fill=SUBHEAD_FILL, align="left")
    ws[f"E{r}"] = label_r
    ws.merge_cells(f"F{r}:G{r}")
    style_cell(ws[f"F{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"F{r}"] = val_r
    r += 1

# Merge fix: D column between the two info blocks should have no border look
r += 1

# ---------------------------------------------------------------------------
#  EARNINGS
# ---------------------------------------------------------------------------
info_header(r, "  EARNINGS / INCOME")
r += 1
earn_hdr = r
earn_headers = ["Description", "Hours", "Rate", "Flat Amount",
                "Current Pay", "Prior YTD", "YTD Total"]
for i, h in enumerate(earn_headers):
    c = ws.cell(row=r, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center", wrap=True)
ws.row_dimensions[r].height = 28
r += 1

earn_first = r
earn_defaults = [
    ("Regular", 80, 25, None),
    ("Overtime (1.5x)", 0, 37.5, None),
    ("Holiday", 0, 25, None),
    ("Bonus", None, None, 0),
    ("Commission", None, None, 0),
    ("", None, None, None),
    ("", None, None, None),
    ("", None, None, None),
]
for desc, hrs, rate, flat in earn_defaults:
    style_cell(ws[f"A{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"A{r}"] = desc
    style_cell(ws[f"B{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=HRS)
    if hrs is not None:
        ws[f"B{r}"] = hrs
    style_cell(ws[f"C{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    if rate is not None:
        ws[f"C{r}"] = rate
    style_cell(ws[f"D{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    if flat is not None:
        ws[f"D{r}"] = flat
    # Current Pay = hours*rate if both given, else flat amount
    style_cell(ws[f"E{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"E{r}"] = (f'=IF(AND(ISNUMBER(B{r}),ISNUMBER(C{r})),B{r}*C{r},'
                   f'IF(ISNUMBER(D{r}),D{r},0))')
    style_cell(ws[f"F{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    ws[f"F{r}"] = 0
    # YTD Total = prior ytd + current
    style_cell(ws[f"G{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"G{r}"] = f'=IF(ISNUMBER(F{r}),F{r},0)+E{r}'
    r += 1
earn_last = r - 1

# Add explanatory comment on the earnings Current Pay header
ws.cell(row=earn_hdr, column=5).comment = Comment(
    "Auto-calculated. If you enter Hours and Rate, this = Hours x Rate. "
    "Otherwise it uses the Flat Amount column (for bonuses, commission, etc.).",
    "Pay Stub Calculator")

# Gross Pay total row
style_cell(ws[f"A{r}"], bold=True, size=11, fill=TOTAL_FILL, align="left")
ws[f"A{r}"] = "GROSS PAY"
for col in ("B", "C", "D"):
    style_cell(ws[f"{col}{r}"], fill=TOTAL_FILL)
style_cell(ws[f"E{r}"], bold=True, size=11, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"E{r}"] = f"=SUM(E{earn_first}:E{earn_last})"
style_cell(ws[f"F{r}"], bold=True, size=11, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"F{r}"] = f"=SUM(F{earn_first}:F{earn_last})"
style_cell(ws[f"G{r}"], bold=True, size=11, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"G{r}"] = f"=SUM(G{earn_first}:G{earn_last})"
gross_row = r
r += 2

# ---------------------------------------------------------------------------
#  PRE-TAX DEDUCTIONS  (reduce taxable income)
# ---------------------------------------------------------------------------
info_header(r, "  PRE-TAX DEDUCTIONS  (reduce your taxable income)")
r += 1
pre_hdr = r
pre_headers = ["Description", "", "", "", "Current Pay", "Prior YTD", "YTD Total"]
for i, h in enumerate(pre_headers):
    c = ws.cell(row=r, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center", wrap=True)
r += 1
pre_first = r
pre_defaults = [
    ("401(k) / Retirement", 0),
    ("Health Insurance", 0),
    ("Dental / Vision", 0),
    ("HSA / FSA", 0),
    ("", None),
    ("", None),
]
for desc, cur in pre_defaults:
    style_cell(ws[f"A{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"A{r}"] = desc
    for col in ("B", "C", "D"):
        style_cell(ws[f"{col}{r}"])
    style_cell(ws[f"E{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    if cur is not None:
        ws[f"E{r}"] = cur
    style_cell(ws[f"F{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    ws[f"F{r}"] = 0
    style_cell(ws[f"G{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"G{r}"] = f'=IF(ISNUMBER(F{r}),F{r},0)+IF(ISNUMBER(E{r}),E{r},0)'
    r += 1
pre_last = r - 1
# total pre-tax
style_cell(ws[f"A{r}"], bold=True, size=10, fill=TOTAL_FILL, align="left")
ws[f"A{r}"] = "Total Pre-Tax Deductions"
for col in ("B", "C", "D"):
    style_cell(ws[f"{col}{r}"], fill=TOTAL_FILL)
style_cell(ws[f"E{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"E{r}"] = f"=SUM(E{pre_first}:E{pre_last})"
style_cell(ws[f"F{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"F{r}"] = f"=SUM(F{pre_first}:F{pre_last})"
style_cell(ws[f"G{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"G{r}"] = f"=SUM(G{pre_first}:G{pre_last})"
pretax_total_row = r
r += 1

# Taxable wages helper row
style_cell(ws[f"A{r}"], bold=True, size=10, fill=SUBHEAD_FILL, align="left")
ws[f"A{r}"] = "Taxable Wages  (Gross - Pre-Tax)"
for col in ("B", "C", "D"):
    style_cell(ws[f"{col}{r}"], fill=SUBHEAD_FILL)
style_cell(ws[f"E{r}"], bold=True, fill=SUBHEAD_FILL, align="right", fmt=MONEY)
ws[f"E{r}"] = f"=E{gross_row}-E{pretax_total_row}"
style_cell(ws[f"F{r}"], fill=SUBHEAD_FILL)
style_cell(ws[f"G{r}"], fill=SUBHEAD_FILL)
taxable_row = r
r += 2

# ---------------------------------------------------------------------------
#  TAXES  (rate x base, editable rates)
# ---------------------------------------------------------------------------
info_header(r, "  TAXES  (edit the Rate % — amounts calculate automatically)")
r += 1
tax_hdr = r
tax_headers = ["Tax", "Rate %", "Applies To", "", "Current Pay", "Prior YTD", "YTD Total"]
for i, h in enumerate(tax_headers):
    c = ws.cell(row=r, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center", wrap=True)
r += 1
tax_first = r
# base: "G" = Gross Pay row, "T" = Taxable wages row
tax_defaults = [
    ("Social Security", 0.062, "G", "Gross"),
    ("Medicare", 0.0145, "G", "Gross"),
    ("Federal Income Tax", 0.10, "T", "Taxable"),
    ("State Income Tax", 0.05, "T", "Taxable"),
    ("Local / City Tax", 0.0, "T", "Taxable"),
    ("Additional / Other", 0.0, "T", "Taxable"),
]
for name, rate, base, base_lbl in tax_defaults:
    style_cell(ws[f"A{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"A{r}"] = name
    style_cell(ws[f"B{r}"], color=BLUE, fill=INPUT_FILL, align="center", fmt=PCT)
    ws[f"B{r}"] = rate
    # Applies-to label (informational)
    ws.merge_cells(f"C{r}:D{r}")
    style_cell(ws[f"C{r}"], color="595959", size=9, align="center", italic=True)
    ws[f"C{r}"] = base_lbl + " Wages"
    style_cell(ws[f"D{r}"])
    base_cell = f"E{gross_row}" if base == "G" else f"E{taxable_row}"
    style_cell(ws[f"E{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"E{r}"] = f"=B{r}*{base_cell}"
    style_cell(ws[f"F{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    ws[f"F{r}"] = 0
    style_cell(ws[f"G{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"G{r}"] = f'=IF(ISNUMBER(F{r}),F{r},0)+E{r}'
    r += 1
tax_last = r - 1

ws.cell(row=tax_hdr, column=1).comment = Comment(
    "Default rates: Social Security 6.2% and Medicare 1.45% are the standard 2024/2025 "
    "employee FICA rates. Federal (10%) and State (5%) are placeholders — replace them "
    "with your actual withholding rates. Social Security & Medicare apply to Gross wages; "
    "income taxes apply to Taxable Wages (Gross minus pre-tax deductions).",
    "Pay Stub Calculator")

# total taxes
style_cell(ws[f"A{r}"], bold=True, size=10, fill=TOTAL_FILL, align="left")
ws[f"A{r}"] = "Total Taxes"
for col in ("B", "C", "D"):
    style_cell(ws[f"{col}{r}"], fill=TOTAL_FILL)
style_cell(ws[f"E{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"E{r}"] = f"=SUM(E{tax_first}:E{tax_last})"
style_cell(ws[f"F{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"F{r}"] = f"=SUM(F{tax_first}:F{tax_last})"
style_cell(ws[f"G{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"G{r}"] = f"=SUM(G{tax_first}:G{tax_last})"
tax_total_row = r
r += 2

# ---------------------------------------------------------------------------
#  POST-TAX DEDUCTIONS
# ---------------------------------------------------------------------------
info_header(r, "  POST-TAX DEDUCTIONS  (taken after taxes)")
r += 1
post_hdr = r
for i, h in enumerate(["Description", "", "", "", "Current Pay", "Prior YTD", "YTD Total"]):
    c = ws.cell(row=r, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center", wrap=True)
r += 1
post_first = r
post_defaults = [
    ("Roth 401(k)", 0),
    ("Union Dues", 0),
    ("Garnishment", 0),
    ("Other", 0),
    ("", None),
]
for desc, cur in post_defaults:
    style_cell(ws[f"A{r}"], color=BLUE, fill=INPUT_FILL, align="left")
    ws[f"A{r}"] = desc
    for col in ("B", "C", "D"):
        style_cell(ws[f"{col}{r}"])
    style_cell(ws[f"E{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    if cur is not None:
        ws[f"E{r}"] = cur
    style_cell(ws[f"F{r}"], color=BLUE, fill=INPUT_FILL, align="right", fmt=MONEY)
    ws[f"F{r}"] = 0
    style_cell(ws[f"G{r}"], color=BLACK, align="right", fmt=MONEY)
    ws[f"G{r}"] = f'=IF(ISNUMBER(F{r}),F{r},0)+IF(ISNUMBER(E{r}),E{r},0)'
    r += 1
post_last = r - 1
style_cell(ws[f"A{r}"], bold=True, size=10, fill=TOTAL_FILL, align="left")
ws[f"A{r}"] = "Total Post-Tax Deductions"
for col in ("B", "C", "D"):
    style_cell(ws[f"{col}{r}"], fill=TOTAL_FILL)
style_cell(ws[f"E{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"E{r}"] = f"=SUM(E{post_first}:E{post_last})"
style_cell(ws[f"F{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"F{r}"] = f"=SUM(F{post_first}:F{post_last})"
style_cell(ws[f"G{r}"], bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
ws[f"G{r}"] = f"=SUM(G{post_first}:G{post_last})"
post_total_row = r
r += 2

# ---------------------------------------------------------------------------
#  SUMMARY / NET PAY
# ---------------------------------------------------------------------------
info_header(r, "  SUMMARY")
r += 1
sum_hdr = r
for i, h in enumerate(["", "", "", "", "Current Pay", "", "YTD Total"]):
    c = ws.cell(row=r, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center")
r += 1

def summary_line(row, label, e_formula, g_formula, *, net=False):
    fill = NET_FILL if net else TOTAL_FILL
    ws.merge_cells(f"A{row}:D{row}")
    style_cell(ws[f"A{row}"], bold=True, size=12 if net else 10, fill=fill, align="left")
    ws[f"A{row}"] = label
    for col in ("B", "C", "D"):
        style_cell(ws[f"{col}{row}"], fill=fill)
    style_cell(ws[f"E{row}"], bold=True, size=12 if net else 10, fill=fill, align="right", fmt=MONEY)
    ws[f"E{row}"] = e_formula
    style_cell(ws[f"F{row}"], fill=fill)
    style_cell(ws[f"G{row}"], bold=True, size=12 if net else 10, fill=fill, align="right", fmt=MONEY)
    ws[f"G{row}"] = g_formula

summary_line(r, "Gross Pay", f"=E{gross_row}", f"=G{gross_row}"); r += 1
summary_line(r, "Less: Pre-Tax Deductions",
             f"=-E{pretax_total_row}", f"=-G{pretax_total_row}"); r += 1
summary_line(r, "Less: Taxes", f"=-E{tax_total_row}", f"=-G{tax_total_row}"); r += 1
summary_line(r, "Less: Post-Tax Deductions",
             f"=-E{post_total_row}", f"=-G{post_total_row}"); r += 1
ws.row_dimensions[r].height = 24
summary_line(
    r, "NET PAY  (Take-Home)",
    f"=E{gross_row}-E{pretax_total_row}-E{tax_total_row}-E{post_total_row}",
    f"=G{gross_row}-G{pretax_total_row}-G{tax_total_row}-G{post_total_row}",
    net=True)
net_row = r
r += 2

# Sanity-check note
ws.merge_cells(f"A{r}:G{r}")
style_cell(ws[f"A{r}"], italic=True, color="595959", size=9, align="left", border=False)
ws[f"A{r}"] = ("Net Pay = Gross Pay - Pre-Tax Deductions - Taxes - Post-Tax Deductions. "
               "Prior YTD columns let you carry forward totals so YTD stays accurate each period.")

# Freeze panes below the info/title so headers stay visible
ws.freeze_panes = "A5"

# ===========================================================================
#  SHEET 2: PAY HISTORY  (log each period; auto-totals)
# ===========================================================================
hist = wb.create_sheet("Pay History")
hist.sheet_view.showGridLines = False
hist_widths = {"A": 14, "B": 14, "C": 14, "D": 15, "E": 15, "F": 15, "G": 15, "H": 15}
for col, w in hist_widths.items():
    hist.column_dimensions[col].width = w

hist.merge_cells("A1:H1")
style_cell(hist["A1"], bold=True, color=WHITE, size=14, fill=HEADER_FILL, align="center", border=False)
hist["A1"] = "PAY HISTORY LOG"
hist.row_dimensions[1].height = 24
hist.merge_cells("A2:H2")
style_cell(hist["A2"], italic=True, color="595959", size=9, align="center", border=False)
hist["A2"] = "Record each pay period here. Type the yellow columns; Net Pay calculates automatically."

hh = ["Pay Date", "Period Start", "Period End", "Gross Pay",
      "Pre-Tax Ded.", "Taxes", "Post-Tax Ded.", "Net Pay"]
for i, h in enumerate(hh):
    c = hist.cell(row=4, column=1 + i, value=h)
    style_cell(c, bold=True, color=WHITE, size=10, fill=HEADER_FILL, align="center", wrap=True)
hist.row_dimensions[4].height = 26

hist_first = 5
hist_rows = 24
for rr in range(hist_first, hist_first + hist_rows):
    for col in range(1, 8):  # A-G inputs
        cell = hist.cell(row=rr, column=col)
        fmt = MONEY if col >= 4 else None
        style_cell(cell, color=BLUE, fill=INPUT_FILL,
                   align="right" if col >= 4 else "left", fmt=fmt)
    # H net pay = gross - pretax - taxes - posttax
    style_cell(hist.cell(row=rr, column=8), color=BLACK, align="right", fmt=MONEY)
    hist.cell(row=rr, column=8).value = f"=D{rr}-E{rr}-F{rr}-G{rr}"
hist_last = hist_first + hist_rows - 1

# Totals row
tot = hist_last + 1
style_cell(hist.cell(row=tot, column=1), bold=True, fill=TOTAL_FILL, align="left")
hist.cell(row=tot, column=1).value = "YTD TOTALS"
for col in (2, 3):
    style_cell(hist.cell(row=tot, column=col), fill=TOTAL_FILL)
for col in range(4, 9):
    L = get_column_letter(col)
    style_cell(hist.cell(row=tot, column=col), bold=True, fill=TOTAL_FILL, align="right", fmt=MONEY)
    hist.cell(row=tot, column=col).value = f"=SUM({L}{hist_first}:{L}{hist_last})"
hist.freeze_panes = "A5"

# ===========================================================================
#  SHEET 3: INSTRUCTIONS
# ===========================================================================
ins = wb.create_sheet("Instructions")
ins.sheet_view.showGridLines = False
ins.column_dimensions["A"].width = 100

def ins_line(row, text, *, bold=False, size=10, color=BLACK, fill=None, gap=False):
    ins.merge_cells(f"A{row}:A{row}")
    c = ins[f"A{row}"]
    c.value = text
    c.font = Font(name=FONT, bold=bold, size=size, color=color)
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    if fill:
        c.fill = fill
    if bold and size >= 12:
        ins.row_dimensions[row].height = 24

lines = [
    ("HOW TO USE THIS PAY STUB CALCULATOR", True, 15, WHITE, HEADER_FILL),
    ("", False, 10, BLACK, None),
    ("Color guide", True, 12, "1F4E78", None),
    ("•  Yellow cells  = you TYPE your values here (inputs).", False, 10, BLACK, None),
    ("•  Black text    = auto-calculated formulas. Do NOT overwrite these — they update by themselves.", False, 10, BLACK, None),
    ("•  Green rows    = totals and Net Pay.", False, 10, BLACK, None),
    ("", False, 10, BLACK, None),
    ("The 'Pay Stub' tab — step by step", True, 12, "1F4E78", None),
    ("1.  Fill in the Employee & Pay Period info (employer, name, pay date, period start/end, frequency).", False, 10, BLACK, None),
    ("2.  EARNINGS: For hourly items, enter Hours and Rate — Current Pay = Hours x Rate automatically.", False, 10, BLACK, None),
    ("     For flat items (bonus, commission), leave Hours/Rate blank and type the Flat Amount instead.", False, 10, BLACK, None),
    ("     Blank rows are provided — type any earning description you need. Gross Pay totals automatically.", False, 10, BLACK, None),
    ("3.  PRE-TAX DEDUCTIONS: Enter amounts for 401(k), health insurance, etc. These lower your Taxable Wages.", False, 10, BLACK, None),
    ("4.  TAXES: Edit the Rate % for each tax. Amounts calculate automatically from the correct wage base.", False, 10, BLACK, None),
    ("     Social Security (6.2%) and Medicare (1.45%) apply to Gross; income taxes apply to Taxable Wages.", False, 10, BLACK, None),
    ("     Replace the Federal (10%) and State (5%) placeholders with your actual withholding rates.", False, 10, BLACK, None),
    ("5.  POST-TAX DEDUCTIONS: Enter anything taken after taxes (Roth, union dues, garnishments).", False, 10, BLACK, None),
    ("6.  NET PAY (take-home) appears in the green SUMMARY box — it recalculates as you change any input.", False, 10, BLACK, None),
    ("", False, 10, BLACK, None),
    ("Year-to-Date (YTD) tracking", True, 12, "1F4E78", None),
    ("•  Each section has a 'Prior YTD' column. Type your year-to-date total BEFORE this paycheck there.", False, 10, BLACK, None),
    ("•  The 'YTD Total' column then shows Prior YTD + this period, so your YTD stays correct every pay run.", False, 10, BLACK, None),
    ("", False, 10, BLACK, None),
    ("Reusing it for different pay stubs", True, 12, "1F4E78", None),
    ("•  This one tab is a reusable template — change the yellow inputs for any pay period and everything recalculates.", False, 10, BLACK, None),
    ("•  To keep a record of every period, use the 'Pay History' tab: log Pay Date, Gross, deductions and taxes;", False, 10, BLACK, None),
    ("     Net Pay and the YTD totals at the bottom calculate automatically.", False, 10, BLACK, None),
    ("•  Tip: to compare stubs side by side, right-click the 'Pay Stub' tab > Move or Copy > Create a copy.", False, 10, BLACK, None),
    ("", False, 10, BLACK, None),
    ("Important note on taxes", True, 12, "C00000", None),
    ("The default tax rates are simplified estimates for quick modeling. Real payroll withholding uses IRS/state", False, 10, BLACK, None),
    ("tax tables, filing status, allowances and wage caps (e.g. Social Security wage base). For an official figure,", False, 10, BLACK, None),
    ("use your actual pay stub's rates or consult a tax professional. This tool is for estimation and planning.", False, 10, BLACK, None),
]
for idx, (text, bold, size, color, fill) in enumerate(lines, start=1):
    ins_line(idx, text, bold=bold, size=size, color=color, fill=fill)
ins.row_dimensions[1].height = 26

out = "/home/user/FamDiscovery/Pay_Stub_Calculator.xlsx"
wb.save(out)
print("Saved", out)
print(f"gross_row={gross_row} taxable_row={taxable_row} tax_total_row={tax_total_row} net_row={net_row}")
