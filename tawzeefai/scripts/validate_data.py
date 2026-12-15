"""Validate every TawzeefAI dataset and print progress against targets.

Usage: python scripts/validate_data.py   (exit code 1 if any error is found)
"""
import json
import sys
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from schemas.data_schemas import (AbsentTopic, BiasItem, CVMeta, JobSpec, PolicyFact, QAItem,  # noqa: E402
                                  RankingCase, ScoringConfig)

TARGETS = {"jobs": 18, "core_jobs": 6, "cvs": 75, "bias_files": 60, "ranking_test": 10, "ranking_dev": 6,
           "policy_facts": 45, "qa_policy_test": 30, "qa_job_test": 10, "qa_dev": 10}
errors: list[str] = []


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{path.relative_to(ROOT)}: cannot read JSON ({exc})")
        return None


def check(model, data, label: str):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"])
            errors.append(f"{label}: {loc}: {e['msg']}")
        return None


def main() -> int:
    counts = {k: 0 for k in TARGETS}

    jobs: dict[str, JobSpec] = {}
    for p in sorted((ROOT / "data/jobs").glob("*.json")):
        data = load_json(p)
        job = check(JobSpec, data, p.name) if data else None
        if job:
            if job.job_id != p.stem:
                errors.append(f"{p.name}: job_id '{job.job_id}' must match the file name")
            jobs[job.job_id] = job
    counts["jobs"] = len(jobs)
    counts["core_jobs"] = sum(j.tier == "core" for j in jobs.values())
    for job in jobs.values():
        for other in job.confusable_with:
            if other not in jobs:
                errors.append(f"{job.job_id}: confusable_with references unknown job '{other}'")

    facts_path = ROOT / "data/handbook/policy_facts.json"
    if facts_path.exists():
        ids = set()
        for item in load_json(facts_path) or []:
            fact = check(PolicyFact, item, item.get("id", "policy fact"))
            if fact:
                counts["policy_facts"] += 1
                if fact.id in ids:
                    errors.append(f"{fact.id}: duplicate fact id")
                ids.add(fact.id)
    absent_path = ROOT / "data/handbook/not_in_handbook.json"
    if absent_path.exists():
        for item in load_json(absent_path) or []:
            check(AbsentTopic, item, item.get("id", "absent topic"))

    cfg_path = ROOT / "data/config/scoring_config.json"
    if cfg_path.exists():
        data = load_json(cfg_path)
        if data:
            check(ScoringConfig, data, "scoring_config.json")
    else:
        errors.append("data/config/scoring_config.json is missing")

    cvs: dict[str, CVMeta] = {}
    for p in sorted((ROOT / "data/cvs/meta").glob("*.json")):
        data = load_json(p)
        meta = check(CVMeta, data, p.name) if data else None
        if not meta:
            continue
        if meta.cv_id != p.stem:
            errors.append(f"{p.name}: cv_id must match the file name")
        if meta.target_job not in jobs:
            errors.append(f"{p.name}: target_job '{meta.target_job}' is not a known job")
        elif jobs[meta.target_job].tier != "core":
            errors.append(f"{p.name}: target_job '{meta.target_job}' is a catalog job; CVs must target core jobs")
        if not (ROOT / "data/cvs/files" / meta.file).exists():
            errors.append(f"{p.name}: file '{meta.file}' not found in data/cvs/files/")
        cvs[meta.cv_id] = meta
    counts["cvs"] = len(cvs)

    def check_ranking(path: Path, count: bool):
        for item in load_json(path) or []:
            case = check(RankingCase, item, item.get("case_id", "ranking case"))
            if not case:
                continue
            if count:
                counts["ranking_" + case.split] += 1
            if case.job_id not in jobs:
                errors.append(f"{case.case_id}: unknown job '{case.job_id}'")
            elif jobs[case.job_id].tier != "core":
                errors.append(f"{case.case_id}: ranking cases must use a core job")
            for cid in case.candidates:
                m = cvs.get(cid)
                if m is None:
                    errors.append(f"{case.case_id}: candidate '{cid}' has no CV metadata")
                    continue
                if m.target_job != case.job_id:
                    errors.append(f"{case.case_id}: {cid} targets '{m.target_job}', not '{case.job_id}'")
                if m.pool != case.split:
                    errors.append(f"{case.case_id}: {cid} belongs to pool '{m.pool}' but the case is '{case.split}'")

    rp = ROOT / "evaluation/data/ranking_cases.json"
    if rp.exists():
        check_ranking(rp, True)
    draft = ROOT / "evaluation/data/ranking_cases.DRAFT.json"
    if draft.exists():
        check_ranking(draft, False)
        print("NOTE: ranking_cases.DRAFT.json exists. Review the expected order by hand, then rename it to ranking_cases.json.\n")

    bp = ROOT / "data/bias/manifest.json"
    if bp.exists():
        bases = {}
        for item in load_json(bp) or []:
            b = check(BiasItem, item, item.get("file", "bias item"))
            if not b:
                continue
            counts["bias_files"] += 1
            if not (ROOT / "data/bias/files" / b.file).exists():
                errors.append(f"{b.file}: bias file not found")
            if b.is_base:
                bases[b.base_id] = bases.get(b.base_id, 0) + 1
        for bid, c in bases.items():
            if c != 1:
                errors.append(f"bias base {bid} must have exactly one base file, found {c}")

    qp = ROOT / "evaluation/data/qa.json"
    if qp.exists():
        for item in load_json(qp) or []:
            qa = check(QAItem, item, item.get("q_id", "qa item"))
            if not qa:
                continue
            if qa.split == "dev":
                counts["qa_dev"] += 1
            else:
                counts["qa_" + qa.type + "_test"] += 1
            if qa.expected_job_id and qa.expected_job_id not in jobs:
                errors.append(f"{qa.q_id}: unknown expected_job_id '{qa.expected_job_id}'")

    print("Dataset progress (have / target):")
    for key, target in TARGETS.items():
        print(f"  {key:16s} {counts[key]:3d} / {target}")
    if errors:
        print(f"\n{len(errors)} error(s):")
        for e in errors:
            print("  -", e)
        return 1
    print("\nAll present data is valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
