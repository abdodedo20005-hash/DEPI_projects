"""Create data/hire_patterns/hire_patterns.json: anonymised SYNTHETIC profiles of past successful hires (3 per core job).

Built from the strong sample CVs' ground truth (skills, years, education field) with no personal data. They are support
material for HR (the third RAG collection) and are never used in scoring, because past hiring patterns can carry old biases.
Usage: python scripts/build_hire_patterns.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    jobs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "data/jobs").glob("*.json")}
    metas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data/cvs/meta").glob("*.json"))]
    patterns, per_job = [], {}
    for m in metas:
        if m["quality_label"] != "strong" or per_job.get(m["target_job"], 0) >= 3:
            continue
        per_job[m["target_job"]] = per_job.get(m["target_job"], 0) + 1
        gt, title = m["ground_truth"], jobs[m["target_job"]]["title"]
        skills = ", ".join(gt["evidence_skills"][:6])
        patterns.append({
            "pattern_id": f"hp_{len(patterns) + 1:02d}", "job_id": m["target_job"], "synthetic": True,
            "years_experience": gt["relevant_years"], "education_field": gt["education_field"], "key_skills": gt["evidence_skills"][:6],
            "summary": (f"Past successful hire for {title}: {gt['relevant_years']} years of relevant experience, education in "
                        f"{gt['education_field']}, hands-on evidence of {skills}."),
        })
    out = ROOT / "data/hire_patterns/hire_patterns.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(patterns, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(patterns)} patterns")


if __name__ == "__main__":
    main()
