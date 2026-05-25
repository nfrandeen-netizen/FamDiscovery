# FamDiscovery

California family law third-party document inventory service.

Law firms send a ZIP of 50–300+ PDFs from a discovery production; FamDiscovery uses Claude
to classify each document, assigns Bates numbers, organizes the files, detects gaps in the
production, and returns a professional inventory report.

This is a document-inventory tool. **It does not prepare legal documents or give legal
advice.**

## Project status

Phase 1 in progress. Currently built:

- [x] Project skeleton (`backend/`, `frontend/`, `tests/`)
- [x] `backend/config.py` — env-backed settings loader
- [x] `backend/extractor.py` — Claude Haiku 4.5 classifier with chunking, retry, parallel batches
- [x] `tests/test_extractor.py` — unit tests + live integration test
- [ ] `backend/bates.py`
- [ ] `backend/organizer.py`
- [ ] `backend/gap_detector.py`
- [ ] `backend/report_generator.py`
- [ ] `backend/models.py`
- [ ] `backend/main.py` (FastAPI)
- [ ] Frontend (React)

## Local setup

Requirements: Python 3.11+ (3.14 also works), an Anthropic API key from
[console.anthropic.com](https://console.anthropic.com/settings/keys).

```powershell
# from the project root
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Configure your API key
copy .env.example .env
# Open .env in a text editor and paste your real key after ANTHROPIC_API_KEY=
```

## Running the extractor tests

Unit tests (no API key or network needed):

```powershell
pytest tests/ -v -k "not live"
```

Live integration test against real PDFs:

1. Drop one or more PDFs into `samples/` (bank statements, pay stubs, tax returns).
   Use your own personal docs or publicly-available specimens — **never real client data.**
2. Run:

```powershell
pytest tests/test_extractor.py::test_live_extraction_against_samples -v -s
```

The `-s` flag lets you see the printed JSON output for each document.

## Security

- `.env` is gitignored — never commit your API key.
- Client documents must never be logged or stored permanently. The S3 lifecycle policy
  (added in a later phase) auto-deletes uploads after 7 days.
- `samples/` is gitignored. Keep test PDFs local only.
