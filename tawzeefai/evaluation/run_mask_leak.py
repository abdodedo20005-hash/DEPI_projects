"""Measure planted PII leakage after real parsing and masking across sample CVs."""
import json
from pathlib import Path

from app.config import settings
from app.ingest.extract import extract_text
from app.ingest.mask import mask_pii
from app.ingest.parse import parse_cv


ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    if settings.llm_provider == "fake" and not settings.llm_providers:
        print("Configure a real LLM in .env first.")
        return 2

    rows = []
    for meta_path in sorted((ROOT / "data/cvs/meta").glob("*.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        content = (ROOT / "data/cvs/files" / meta["file"]).read_bytes()
        extracted = extract_text(meta["file"], content)
        parsed = parse_cv(extracted.text)
        masked = mask_pii(parsed).model_dump(mode="json")
        serialized = json.dumps(masked, ensure_ascii=False).lower()
        leaked = [
            key
            for key in ("name", "email", "phone", "governorate", "dob", "university")
            if str(meta["planted_pii"][key]).lower() in serialized
        ]
        rows.append({"cv_id": meta["cv_id"], "leaked": leaked})

    summary = {
        "cvs": len(rows),
        "leaked_cvs": sum(bool(row["leaked"]) for row in rows),
        "total_leaks": sum(len(row["leaked"]) for row in rows),
        "rows": rows,
    }
    out = ROOT / "evaluation/results/mask_leak_latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ("cvs", "leaked_cvs", "total_leaks")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
