import json
import re
from pathlib import Path

import pytest

from app.llm import FakeLLM, set_llm

ROOT = Path(__file__).resolve().parents[2]


def load_meta(n: int) -> dict:
    return json.loads((ROOT / f"data/cvs/meta/cv_{n:03d}.json").read_text(encoding="utf-8"))


def cv_bytes(meta: dict) -> bytes:
    return (ROOT / "data/cvs/files" / meta["file"]).read_bytes()


def ideal_extraction(meta: dict) -> dict:
    """What a perfect parser would return for this CV (built from the planted ground truth)."""
    pii, gt = meta["planted_pii"], meta["ground_truth"]
    return {"name": pii["name"], "email": pii["email"], "phone": pii["phone"], "governorate": pii["governorate"],
            "date_of_birth": pii["dob"], "gender": pii["gender"], "marital_status": gt.get("marital_status"),
            "military_status": gt.get("military_status") or None, "skills": gt["listed_skills"],
            "experience": [{"title": "Analyst", "company": "Nile Analytics", "start_year": 2022, "end_year": None,
                            "bullets": [f"Built reports using {gt['listed_skills'][0]}"]}],
            "education": [{"degree": "Bachelor", "field": gt["education_field"], "institution": pii["university"], "year": 2020}],
            "projects": [], "languages": ["Arabic (Native)", "English"]}


@pytest.fixture()
def fake_llm():
    llm = FakeLLM()
    set_llm(llm)
    yield llm
    set_llm(None)


def fake_for(meta: dict):
    return lambda system, user: ideal_extraction(meta)


NAME_LINE = re.compile(r"\S")
