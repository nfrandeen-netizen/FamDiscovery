# FamDiscovery

**Automated document-inventory service for California family law discovery.**

When a law firm receives the other side's financial disclosures in a divorce, a
paralegal opens a ZIP of 50–300+ unlabeled PDFs — bank statements, pay stubs,
brokerage and retirement statements, tax returns, 1099s, mortgage statements —
and has to turn that pile into something a case team can actually use. That
means: identify what each document is, Bates-number every page, rename and
organize the files, figure out *what's missing* from the production, and write
it all up in a report. By hand, on a large production, that's a day or more of
tedious, error-prone work.

**FamDiscovery does it in under a minute** and produces a professional inventory
report, an Excel index, and a Bates-stamped, neatly foldered document set —
plus a gap analysis that tells the attorney exactly which statements to demand
in a meet-and-confer.

> This is a document-inventory tool. **It does not prepare legal documents or
> give legal advice.**

---

## Why I built this

I started FamDiscovery in **May 2026** after looking closely at how much manual
effort goes into processing a third-party financial-document production in a
family law matter — sorting, labeling, Bates-stamping, and gap-checking a few
hundred PDFs by hand. It's slow, exacting work, and exactly the kind of
structured, repetitive task that today's AI is good enough to take on.

I wanted to see how far I could automate it end-to-end, so a paralegal's time
and judgment go to the parts that actually need a person — reviewing the
substance and deciding what to demand next — instead of the mechanical sorting.
The core build (classifier, Bates numbering, organizing, gap detection, and
reporting) came together that month; I've since expanded it into a fully
runnable, no-API-key demo so anyone can see it work.

The design goal throughout: **let AI do the tedious first pass, and make its
work checkable.** Every document the model is unsure about is flagged for
manual review rather than quietly guessed, and the whole run is backed by a
machine-readable manifest — so a human always stays in the loop.

---

## See the output first

You don't have to run anything — a real deliverable bundle is checked into
[`sample_output/`](sample_output/):

- **[`DEMO-2026-001_Inventory_Report.pdf`](sample_output/DEMO-2026-001_Inventory_Report.pdf)** — the client-facing report
- **[`DEMO-2026-001_Inventory.xlsx`](sample_output/DEMO-2026-001_Inventory.xlsx)** — the filterable index
- **[`organized_bundle_sample/`](sample_output/organized_bundle_sample/)** — Bates-stamped, renamed PDFs sorted into category folders

## Run it yourself — no API key needed

```bash
pip install -r requirements.txt
python -m scripts.run_demo
```

That generates a synthetic 50-document production (fictional financial PDFs) and
runs the **entire real pipeline** against it, writing a fresh bundle to
`output/`. It needs no network access and no Anthropic key — see
[How the demo works](#how-the-demo-works-and-why-its-honest) below.

```
python -m scripts.run_demo --preset 100   # a bigger production
python -m scripts.run_demo --preset 300   # a large one
```

---

## What it does, step by step

| Stage | Module | What happens |
|-------|--------|--------------|
| 1. Classify | `backend/extractor.py` | Each PDF is sent to **Claude Haiku 4.5**, which identifies the document type and pulls structured metadata (institution, account last-4, statement period, tax year, schedules…). Large files are chunked; calls run in parallel with retry/back-off. |
| 2. Bates-number | `backend/bates.py` | Every page gets a sequential Bates number (e.g. `LP00042`) stamped in the corner, using the opposing firm's prefix. |
| 3. Deduplicate | `backend/organizer.py` | Byte-for-byte re-productions of the same statement are detected and set aside so the index isn't padded with copies. |
| 4. Organize | `backend/organizer.py` | Files are renamed to a consistent `Institution_Type_Acct_Period_Bates.pdf` convention and sorted into category folders (Bank_Accounts, Retirement, Tax_Returns…). |
| 5. Detect gaps | `backend/gap_detector.py` | The produced documents are compared against the discovery period the RFP asked for. Missing monthly statements, missing tax years and schedules, thin pay-stub coverage, and un-produced retirement plan documents are all flagged by severity. |
| 6. Report | `backend/report_generator.py`, `backend/excel_exporter.py` | A polished PDF report, an Excel index, and a machine-readable `manifest.json` are written out. |

`backend/pipeline.py` orchestrates the whole run.

### The gap analysis is the point

Anyone can list the documents that *are* in a production. The value to a case
team is knowing what *isn't*. If the request was for five years of statements on
a Wells Fargo checking account but only nine months came back, that's a hole in
the disclosure — and FamDiscovery names it precisely:

> **Bank statements — First Meridian Bank …2459** — missing `2024-01 through 2024-06` — **HIGH**

That's a ready-made meet-and-confer list.

---

## How the demo works (and why it's honest)

The classification step normally calls Claude, which needs an API key and
network access — awkward for anyone who just wants to see the tool run. So the
project ships two classifiers behind **one interface**:

- **`backend/extractor.py`** — the real one. Sends PDFs to Claude Haiku 4.5.
- **`backend/demo_extractor.py`** — the offline one. The synthetic generator
  (`scripts/generate_test_docs.py`) stamps a ground-truth label into each PDF's
  metadata; the demo extractor reads it back.

Both return the **exact same record schema**, so the pipeline can't tell them
apart. When you run the demo, stages 2–6 — Bates numbering, dedup, organizing,
gap detection, and reporting — are all the *real production code*; the only
thing swapped out is the model call. A real client PDF never carries the
embedded label, so if the offline extractor ever sees one it flags it for
manual review instead of guessing.

```python
# pipeline.py accepts the classifier as a parameter
run_pipeline(..., extract_fn=demo_extractor.extract_documents)  # offline demo
run_pipeline(...)                                               # live: Claude Haiku
```

## Running against real documents

Use `scripts/run_inventory.py` to point the live pipeline at an actual
production — a folder of PDFs or a ZIP. Set up once:

```bash
cp .env.example .env          # paste your Anthropic API key into .env
cp matter.example.json matter.json   # then edit matter.json for the case (gitignored)
```

Then inspect the production without spending anything, and run it for real:

```bash
# 1. Dry run — validates the matter file, lists the documents, no AI calls, no cost
python -m scripts.run_inventory --input "path/to/production_or.zip" --matter matter.json --dry-run

# 2. Classify for real (calls Claude), and delete the working copies afterward
python -m scripts.run_inventory --input "path/to/production_or.zip" --matter matter.json --purge
```

- `--input` takes a **folder or a `.zip`** (extracted for you; subfolders searched).
- Your **original files are never modified** — the tool works on staged copies.
- After the run it prints every document flagged for **manual review** so you
  know exactly what to check.
- `--purge` enables zero-retention: the staged copies are deleted once the
  deliverable is written.

Requirements: Python 3.11+, an Anthropic API key from
[console.anthropic.com](https://console.anthropic.com/settings/keys).

> Use your own documents or a test set while shaking out bugs. Before a real
> client matter, confirm with your supervising attorney that documents may be
> sent to the Anthropic API, and **verify every classification, Bates range, and
> gap** — the tool is an assistant, not the final word.

## Tests

Over 100 unit tests cover Bates numbering, organizing, dedup, gap detection,
and the offline ground-truth round trip. No API key or network required:

```bash
pytest -k "not live"
```

A `live` integration test that hits the real Claude API is included but
deselected by default.

## Project layout

```
backend/
  config.py            env-backed settings
  extractor.py         live classifier (Claude Haiku 4.5)
  demo_extractor.py    offline classifier (reads embedded ground truth)
  bates.py             Bates numbering + page stamping
  organizer.py         dedup, renaming, foldering
  gap_detector.py      production gap analysis
  report_generator.py  PDF inventory report
  excel_exporter.py    Excel index
  pipeline.py          end-to-end orchestration
scripts/
  generate_test_docs.py  synthetic financial-PDF generator (with embedded truth)
  run_demo.py            one-command, no-API-key demo
tests/                 unit + integration tests
sample_output/         a checked-in example deliverable bundle
```

## Security & data handling

Third-party financial disclosures are some of the most sensitive material a
firm handles, so confidentiality is a first-class design goal — not an
afterthought.

**Zero Data Retention by design**

- **No client document is retained after processing.** With zero-retention mode
  on (`PURGE_SOURCES_AFTER_RUN=1`, or `run_pipeline(..., purge_sources=True)`),
  the source PDFs are deleted as soon as the deliverable bundle is produced. The
  service keeps the inventory report the firm asked for — not the underlying
  documents.
- **Client document contents are never logged.** The pipeline logs filenames and
  counts for progress, never the text inside a document.
- **No training on client data.** The classifier uses Claude via the Anthropic
  API, which does not train models on data submitted through it. For production
  use, the model calls are designed to run under an Anthropic **Zero Data
  Retention agreement**, so document contents sent for classification are not
  retained provider-side beyond the request. (ZDR is an account-level
  arrangement a firm sets up with Anthropic; confirm current terms and
  eligibility with them.)
- `.env` is gitignored — API keys never get committed.
- `samples/` and `output/` are gitignored — client documents stay local and are
  never checked in. (`sample_output/` holds only synthetic, fictional demo data.)
- Every document in this repo's demos is randomly generated and fictional.
