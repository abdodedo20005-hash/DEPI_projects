"""Run the six-agent pipeline end to end on sample CVs, with no API key and no model (LLM_PROVIDER=fake).

    python manage.py agents

It builds a throwaway SQLite database in the system temp folder, ingests three of the sample CVs (a strong one, a weak
one and one that carries a prompt injection), and prints what every agent reported and why the orchestrator chose the
route it chose. Your own database is never touched.

With a real key (LLM_PROVIDERS=groq,gemini in .env) the same command runs the same agents on the real models, and the
`[llm]` tag shows that the model, not the fallback rule, produced each answer.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="tawzeef_agents_"))
# the environment must be set BEFORE app.config is imported: it reads these once, at import time
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'agents_demo.db'}"
os.environ["UPLOAD_DIR"] = str(_TMP / "uploads")
os.environ.setdefault("APP_ENV", "dev")

import json  # noqa: E402
from app.config import settings
from app import seed  # noqa: E402
from app.agents.graph import run_application_pipeline_traced  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.ingest.service import ingest_cv  # noqa: E402
from app.models import Application, AuditLog, StatusHistory, User  # noqa: E402
from sqlalchemy import select  # noqa: E402

# (CV number, why it is interesting)
SAMPLES = [
    (17, "a strong CV: the whole flow runs"),
    (9, "a weak CV: the score sends it to a human"),
    (73, "a CV with a prompt injection: the screening agent stops it"),
]


def _meta(number: int) -> dict:
    return json.loads((ROOT / f"data/cvs/meta/cv_{number:03d}.json").read_text(encoding="utf-8"))


def _show(state: dict, number: int, why: str) -> None:
    """Print one agent per block, then the route and the reasons for it."""
    meta = _meta(number)
    application = state.get("_application")
    print("=" * 78)
    print(f"CV cv_{number:03d}  ->  job {meta['target_job']}  (application {application.id})")
    print(f"why this CV is here: {why}")
    print("-" * 78)
    for name, report in state["agents"].items():
        tag = "[llm] " if report.used_llm else "[rule]"
        print(f"  {name:<9} {tag} tools: {', '.join(report.tools_used)}")
        output = report.output
        if name == "parser":
            print(f"            summary: {output['summary']}")
            print(f"            seniority: {output['seniority']}, complete: {output['profile_complete']}")
        elif name == "screening":
            print(f"            verdict: {output['verdict']}, signals: {output['signals'] or 'none'}")
            print(f"            {output['explanation']}")
        elif name == "ranking":
            print(f"            fit: {output['fit']} -> recommendation: {output['recommendation']}")
            print(f"            reasons: {'; '.join(output['reasons']) or 'none'}")
        elif name == "bias":
            print(f"            risk: {output['risk']} -> recommendation: {output['recommendation']}")
            print(f"            identity fields checked (names only): {', '.join(output['attributes_considered'])}")
        elif name == "policy":
            print(f"            checked: {output['checked']}, compliant: {output['compliant']}")
            print(f"            sources: {output['sources'] or 'none'}")
        print()
    if state.get("halt"):
        print(f"  HALTED by the orchestrator: {state['halt']['signals']}")
        print("  ranking, bias and policy never ran: the suspicious text was never read as an application.")
    print(f"  RESULT: {state['route']}   score {(state.get('score') or {}).get('total', 'not scored')}")
    print(f"  reasons: {'; '.join(state['reasons']) or 'nothing objected'}")
    print()


def main() -> int:
    numbers = [int(arg) for arg in sys.argv[1:] if arg.isdigit()] or [n for n, _ in SAMPLES]
    init_db()
    with SessionLocal() as db:
        seed.seed_users(db)
        seed.seed_jobs(db)
        seed.seed_slots(db)
        print("building the policy search index for this throwaway database (a few seconds)...")
        seed.seed_rag(db)
        print(f"LLM provider: {settings.llm_providers or settings.llm_provider}\n")

        for number in numbers:
            meta = _meta(number)
            user = User(email=f"demo{number}@example.com", hashed_password="x", full_name="Demo Candidate",
                        role="candidate")
            db.add(user)
            db.flush()
            application = Application(candidate_id=user.id, job_id=meta["target_job"], status="applied")
            db.add(application)
            db.commit()
            ingest_cv(db, application, user, meta["file"], (ROOT / "data/cvs/files" / meta["file"]).read_bytes())
            state = run_application_pipeline_traced(db, application.id)
            state["_application"] = application
            why = next((text for n, text in SAMPLES if n == number), "chosen on the command line")
            _show(state, number, why)

        # the audit trail of the first application, which is what HR and the examiner can read afterwards
        first = db.scalars(select(Application.id).order_by(Application.id)).first()
        print("=" * 78)
        print(f"audit trail and status history of application {first}")
        print("-" * 78)
        for row in db.scalars(select(StatusHistory).where(StatusHistory.application_id == first)
                              .order_by(StatusHistory.id)):
            print(f"  status_history  {row.status:<12} {row.note}")
        for row in db.scalars(select(AuditLog).where(AuditLog.entity_id == str(first)).order_by(AuditLog.id)):
            agent = row.details.get("agent", "")
            print(f"  audit_log       {row.action:<22} {agent:<10} {json.dumps(row.details)[:110]}")
        print(f"\nthrowaway database: {_TMP / 'agents_demo.db'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
