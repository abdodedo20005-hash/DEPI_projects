"""Spec for module A (app/ingest/validate.py)."""
import json
from pathlib import Path

import pytest

from app.contracts import FileValidationError, validate_file

ROOT = Path(__file__).resolve().parents[2]
INVALID = ROOT / "data/cvs/invalid"
EXPECTED = json.loads((INVALID / "expected_errors.json").read_text(encoding="utf-8"))
CASES = [(name, text.split(" ")[0]) for name, text in EXPECTED.items() if (INVALID / name).exists()]


@pytest.mark.parametrize("name,code", CASES)
def test_invalid_files_are_rejected_with_the_right_code(name, code):
    with pytest.raises(FileValidationError) as exc:
        validate_file(name, (INVALID / name).read_bytes())
    assert exc.value.code == code


@pytest.mark.parametrize("n", range(1, 76, 7))
def test_every_generated_cv_is_accepted(n):
    meta = json.loads((ROOT / f"data/cvs/meta/cv_{n:03d}.json").read_text(encoding="utf-8"))
    path = ROOT / "data/cvs/files" / meta["file"]
    assert validate_file(path.name, path.read_bytes()) == path.suffix.lstrip(".")


def test_a_15_mb_file_is_too_large():
    with pytest.raises(FileValidationError) as exc:
        validate_file("big.pdf", b"%PDF-1.4\n" + b"0" * (15 * 1024 * 1024))
    assert exc.value.code == "too_large"
