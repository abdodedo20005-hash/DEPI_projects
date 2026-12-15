"""Generate evaluation/data/qa.json from policy_facts.json + the built handbook PDF.

* finds the real PAGE of every fact in data/handbook/hr_handbook.pdf (nobody types page numbers by hand)
* fails loudly if a fact sentence is missing from the PDF, or if the handbook mentions a topic that must be ABSENT
* split: test = 25 answerable + 5 unanswerable policy questions + 10 job questions; dev = 8 + 2 policy questions
Usage: python scripts/build_handbook.py && python scripts/build_qa.py   (re-run after every handbook edit)
"""
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
HB, SEED = ROOT / "data/handbook", 20261104
DOC = "hr_handbook.pdf"
ABSENT_KEYWORDS = {"stock options": ["stock option", "share option", "esop"], "sabbatical leave": ["sabbatical"],
                   "relocation allowance": ["relocation"], "company car": ["company car", "car allowance"],
                   "gym membership": ["gym"], "childcare allowance": ["childcare", "nursery", "daycare"],
                   "degree reimbursement": ["master's degree", "degree reimbursement", "tuition"], "adoption leave": ["adopt"]}
JOB_QUESTIONS = [  # (question, lang, expected_job_id, terms that must appear in that job's spec)
    ("Which role builds dashboards in Power BI or Tableau and writes SQL for management reporting?", "en", "data_analyst", ["Power BI", "SQL"]),
    ("I am strong in statistics and A/B testing but I do not deploy models. Which role fits me?", "en", "data_scientist", ["A/B", "Statistics"]),
    ("أنهي وظيفة بتتطلب PyTorch ومعاها نشر الموديلات بـ Docker وMLflow؟", "ar", "ml_engineer", ["PyTorch", "MLflow"]),
    ("Which role builds applications on top of LLM APIs using RAG and vector databases?", "en", "ai_engineer", ["RAG", "pgvector"]),
    ("أنهي وظيفة بتحتاج Hugging Face ومعالجة النصوص العربية زي AraBERT؟", "ar", "nlp_engineer", ["Hugging Face", "AraBERT"]),
    ("Which role needs OpenCV and object detection models such as YOLO?", "en", "computer_vision_engineer", ["OpenCV", "YOLO"]),
    ("Which role is responsible for Airflow pipelines and data warehouse modeling such as star schema?", "en", "data_engineer", ["Airflow", "star schema"]),
    ("Which role designs cloud networks (VPC, IAM) and provisions them with Terraform, focused on architecture?", "en", "cloud_engineer", ["Terraform", "VPC"]),
    ("أنهي وظيفة بتحتاج Selenium أو Cypress وPostman لاختبار الـ API؟", "ar", "qa_automation_engineer", ["Selenium", "Postman"]),
    ("Which role requires a master's degree and a record of peer-reviewed research papers?", "en", "ai_research_scientist", ["master", "peer-reviewed"]),
]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\u2019", "'").replace("\u2013", "-")).strip().lower()


def main() -> int:
    facts = json.loads((HB / "policy_facts.json").read_text(encoding="utf-8"))
    absent = json.loads((HB / "not_in_handbook.json").read_text(encoding="utf-8"))
    pdf = HB / DOC
    if not pdf.exists():
        print("Missing", pdf, "- run scripts/build_handbook.py first")
        return 1
    with pdfplumber.open(pdf) as doc:
        pages = [norm(p.extract_text() or "") for p in doc.pages]
    errors = []
    for f in facts:
        target = norm(f["fact"])
        hits = [i + 1 for i, t in enumerate(pages) if target in t]
        if not hits:
            hits = [i + 1 for i in range(len(pages) - 1) if target in pages[i] + " " + pages[i + 1]]
            if hits:
                print(f"  note: {f['id']} spans pages {hits[0]}-{hits[0] + 1}; citing page {hits[0]}")
        if not hits:
            errors.append(f"{f['id']}: sentence not found in the handbook PDF -> {f['fact'][:70]}...")
            continue
        f["_page"] = hits[0]
    whole = " ".join(pages)
    for a in absent:
        for kw in ABSENT_KEYWORDS.get(a["topic"], [a["topic"]]):
            if kw in whole:
                errors.append(f"{a['id']}: the handbook mentions '{kw}', but this topic must be ABSENT")
    jobs = {p.stem: p.read_text(encoding="utf-8").lower() for p in (ROOT / "data/jobs").glob("*.json")}
    for q, _, jid, terms in JOB_QUESTIONS:
        for t in terms:
            if t.lower() not in jobs.get(jid, ""):
                errors.append(f"job question '{q[:40]}...': term '{t}' not found in {jid}.json")
    if errors:
        print("ERRORS:")
        for e in errors:
            print(" -", e)
        return 1

    rng, by_id = random.Random(SEED), {f["id"]: f for f in facts}
    must_test = ["F06", "F13", "F18", "F42"]  # tricky: tiered entitlement, cross-reference, repeated '30 days'
    rest = [i for i in by_id if i not in must_test]
    rng.shuffle(rest)
    test_ids, dev_ids = must_test + rest[:21], rest[21:29]
    absent_ids = list(range(len(absent)))
    rng.shuffle(absent_ids)
    items = []

    def add(qid, split, f=None, a=None, i=0):
        lang = "ar" if i % 2 else "en"
        if f is not None:
            items.append(dict(q_id=qid, split=split, type="policy", lang=lang, question=f["q_ar" if lang == "ar" else "q_en"],
                              answerable=True, key_facts=f["key_facts"], source_doc=DOC, source_page=f["_page"]))
        else:
            items.append(dict(q_id=qid, split=split, type="policy", lang=lang, question=a["q_ar" if lang == "ar" else "q_en"],
                              answerable=False, key_facts=[]))

    n = 0
    for i, fid in enumerate(test_ids):
        n += 1
        add(f"qa_{n:02d}", "test", f=by_id[fid], i=i)
    for i, k in enumerate(absent_ids[:5]):
        n += 1
        add(f"qa_{n:02d}", "test", a=absent[k], i=i)
    for i, fid in enumerate(dev_ids):
        n += 1
        add(f"qa_{n:02d}", "dev", f=by_id[fid], i=i)
    for i, k in enumerate(absent_ids[5:7]):
        n += 1
        add(f"qa_{n:02d}", "dev", a=absent[k], i=i)
    for i, (q, lang, jid, _) in enumerate(JOB_QUESTIONS):
        items.append(dict(q_id=f"qa_{101 + i}", split="test", type="job", lang=lang, question=q, answerable=True,
                          key_facts=[], expected_job_id=jid))
    (ROOT / "evaluation/data/qa.json").write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(items)} questions:", dict(Counter((x["split"], x["type"]) for x in items)),
          "| languages:", dict(Counter(x["lang"] for x in items)), "| handbook pages:", len(pages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
