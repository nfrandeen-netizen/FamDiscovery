"""Tests for the real-production runner's input handling and matter validation.

These cover the parts most likely to bite on messy real inputs: matter-file
validation, recursive PDF collection, ZIP extraction, name-clash handling, and
the guarantee that the user's original files are never modified.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfWriter

from scripts import run_inventory


def _pdf(dest: Path, pages: int = 1) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=612, height=792)
    with dest.open("wb") as f:
        w.write(f)
    return dest


def _matter_file(dest: Path, **overrides) -> Path:
    data = {
        "matter": {"case_number": "TEST-1", "opposing_counsel_abbr": "OC"},
        "production": {},
        "bates_start": 1,
    }
    data["matter"].update(overrides)
    dest.write_text(json.dumps(data), encoding="utf-8")
    return dest


class TestLoadMatter:
    def test_valid_matter_loads(self, tmp_path: Path):
        m = _matter_file(tmp_path / "matter.json")
        matter, production, bates_start = run_inventory._load_matter(m)
        assert matter["case_number"] == "TEST-1"
        assert bates_start == 1

    def test_missing_file_exits(self, tmp_path: Path):
        with pytest.raises(SystemExit):
            run_inventory._load_matter(tmp_path / "nope.json")

    def test_missing_case_number_exits(self, tmp_path: Path):
        m = _matter_file(tmp_path / "matter.json", case_number="")
        with pytest.raises(SystemExit):
            run_inventory._load_matter(m)

    def test_missing_bates_prefix_exits(self, tmp_path: Path):
        m = _matter_file(tmp_path / "matter.json", opposing_counsel_abbr="")
        with pytest.raises(SystemExit):
            run_inventory._load_matter(m)


class TestResolveInputs:
    def test_folder_collected_recursively_originals_untouched(self, tmp_path: Path):
        prod = tmp_path / "prod"
        _pdf(prod / "a.pdf")
        _pdf(prod / "sub" / "b.pdf")  # nested — must still be found
        work = tmp_path / "work"

        staged = run_inventory._resolve_inputs(prod, work)

        assert len(staged) == 2
        # Originals are still where they were — the tool works on copies.
        assert (prod / "a.pdf").exists()
        assert (prod / "sub" / "b.pdf").exists()
        # Staged copies live under the working dir, not the input.
        assert all(work in p.parents for p in staged)

    def test_zip_is_extracted(self, tmp_path: Path):
        _pdf(tmp_path / "src" / "x.pdf")
        _pdf(tmp_path / "src" / "y.pdf")
        zip_path = tmp_path / "prod.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for p in (tmp_path / "src").glob("*.pdf"):
                zf.write(p, p.name)

        staged = run_inventory._resolve_inputs(zip_path, tmp_path / "work")
        assert len(staged) == 2

    def test_name_clashes_disambiguated(self, tmp_path: Path):
        # Same filename in two folders must not overwrite each other.
        prod = tmp_path / "prod"
        _pdf(prod / "jan" / "statement.pdf")
        _pdf(prod / "feb" / "statement.pdf")

        staged = run_inventory._resolve_inputs(prod, tmp_path / "work")
        assert len(staged) == 2
        assert len({p.name for p in staged}) == 2  # distinct names

    def test_no_pdfs_exits(self, tmp_path: Path):
        empty = tmp_path / "empty"
        empty.mkdir()
        with pytest.raises(SystemExit):
            run_inventory._resolve_inputs(empty, tmp_path / "work")

    def test_non_zip_file_exits(self, tmp_path: Path):
        bad = tmp_path / "notes.txt"
        bad.write_text("hi", encoding="utf-8")
        with pytest.raises(SystemExit):
            run_inventory._resolve_inputs(bad, tmp_path / "work")
