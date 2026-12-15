"""Cross-platform task runner (works on Windows without make).  Usage: python manage.py <command>

  up            start PostgreSQL (docker compose)        down        stop everything
  seed          create demo users, jobs, interview slots  api         run the API + web UI on :8000
  ui            same as api: serves the new web UI from ui/ on :8000
  test          run pytest                                data        validate all datasets
  llm-check     test your LLM key with one tiny request    all-up      docker compose up --build (db + api)
  index         (re)build the RAG search index
  agents        run the six-agent pipeline on sample CVs (no key needed)
  status        show branch, changes, tests, data and roadmap
  eval-policy   run the policy paraphrase evaluation (AR+EN, all 12 documents)
"""
import subprocess
import sys

CMDS = {
    "up": ["docker", "compose", "up", "-d", "db"],
    "down": ["docker", "compose", "down"],
    "all-up": ["docker", "compose", "up", "--build"],
    "seed": [sys.executable, "-m", "app.seed"],
    "api": [sys.executable, "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"],
    "ui": [sys.executable, "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"],
    "test": [sys.executable, "-m", "pytest", "-q"],
    "data": [sys.executable, "scripts/validate_data.py"],
    "llm-check": [sys.executable, "scripts/check_llm.py"],
    "index": [sys.executable, "-m", "app.rag.index"],
    "agents": [sys.executable, "-m", "scripts.agents_demo"],
    "status": [sys.executable, "scripts/project_status.py"],
    "eval-policy": [sys.executable, "-m", "evaluation.run_policy_paraphrases"],
}

HINTS = {
    "api": "Web UI: http://localhost:8000/    API docs: http://localhost:8000/docs",
    "ui": "Web UI: http://localhost:8000/    API docs: http://localhost:8000/docs",
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        print(__doc__)
        sys.exit(1)
    command = sys.argv[1]
    if command in HINTS:
        print(HINTS[command])
    sys.exit(subprocess.call(CMDS[command] + sys.argv[2:]))
