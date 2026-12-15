"""The dev/demo parser (LLM_PROVIDER=fake) must let the full flow run on every sample CV without leaking personal data."""
import pytest

from app.contracts import mask_pii, parse_cv
from app.ingest.extract import extract_text
from tests.ingest.conftest import cv_bytes, load_meta

KEYS = ("name", "email", "phone", "governorate", "dob", "university")


@pytest.mark.parametrize("n", range(1, 76))
def test_default_fake_pipeline_parses_and_masks_every_sample_cv(n):
    meta = load_meta(n)
    text = extract_text(meta["file"], cv_bytes(meta)).text
    parsed = parse_cv(text)  # default FakeLLM from get_llm(): no key, no network
    assert parsed.email == meta["planted_pii"]["email"] and parsed.skills
    out = mask_pii(parsed).model_dump_json().lower()
    for key in KEYS:
        assert meta["planted_pii"][key].lower() not in out, f"cv_{n:03d}: {key} leaked"


def test_upload_with_the_default_fake_llm_is_parsed_then_screened(client, login, db):
    meta = load_meta(5)
    h = login("candidate1")
    app_id = client.post("/applications", json={"job_id": "data_analyst"}, headers=h).json()["id"]
    r = client.post(f"/applications/{app_id}/cv", headers=h, files={"file": (meta["file"], cv_bytes(meta), "application/pdf")})
    assert r.status_code == 200 and r.json()["parse_status"] == "parsed", r.text
    assert r.json()["status"] in ("shortlisted", "hr_review"), r.text  # the orchestrator continued after the parse
