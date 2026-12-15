# TawzeefAI: instructions for AI coding agents (Copilot, Claude Code, Codex)

Project: DEPI capstone "HR & Recruitment Screening Assistant". The AI recommends, HR decides: every score is explainable,
nothing is rejected automatically, every decision is audited. Deadline: discussions 5-15 Dec 2026, code freeze 27 Nov 2026.

## How to talk and write
- Talk to the user in Arabic (Egyptian is fine), short and clear; they are a student and the team is new to this.
- ALL code, comments, docstrings, log/print messages, commit messages and PR text are in English.

## First thing in every session
1. Run `python manage.py status` (shows branch, changes, tests, data, LLM config, next roadmap tasks). Read its output.
2. Read `docs/PROJECT_STATE.md` (what is done, decisions, log) and `docs/ROADMAP.md` (ordered tasks with checkboxes).
3. Never guess the current task: it comes from the branch name (below) and the first unchecked roadmap item.

## Commands (Windows, cmd, venv `.venv` already active in the terminal)
`python manage.py test` (all tests) | `python -m pytest tests/<folder> -v` | `python manage.py data` (validate datasets)
`python manage.py api` / `seed` / `llm-check` | `python manage.py status [--tests]`

## Architecture (read the code, do not re-invent)
- `app/models.py` tables; `app/contracts.py` module-to-module contract (frozen signatures); `app/status.py` roles + status machine
  (rejection only by HR/admin with a written reason); `app/security.py` JWT/RBAC/object-level checks; `app/audit.py` append-only log.
- `app/llm.py` is the ONLY place that talks to an LLM (fake default; free chain `LLM_PROVIDERS=groq,gemini`); `app/embeddings.py` likewise.
- Modules: A `app/ingest/` (done) | B `app/scoring/` | C `app/rag/` | D `app/scheduling/` + `app/agents/` (LangGraph).
- API routers in `app/routers/`; web UI in `ui/` (plain HTML/CSS/JS served by the API at `/`, calls the JSON API only; no Streamlit);
  evaluation scripts in `evaluation/`; data in `data/`.
- Branch -> module: `feature/ingest`=A, `feature/scoring`=B, `feature/rag`=C, `feature/scheduling`=D, anything else = foundation.
- Executable specs: tests marked `NOT_YET` (strict xfail) in `tests/<module>/`. When the implementation makes them pass,
  delete every line containing `NOT_YET` in that file (the definition and each `@NOT_YET`).

## Hard rules (never break)
1. Never read, print, copy or commit `.env`, API keys or tokens. Never put secrets in code, tests, docs or logs.
2. Never change `app/contracts.py` or `app/models.py` unless the user explicitly approves THIS change; explain why first.
3. Work only inside the package of the current branch's module (plus its tests, evaluation script, router and UI page).
4. Never `git push`, never commit to `main`, never rewrite history. Local commits on the current feature branch are allowed.
5. Personal data stays out of logs/audit; scoring only ever sees the masked CV; no real people's data, only synthetic data.
6. Tune thresholds and prompts on the `dev` split only; report numbers on `test`; never edit expected results to make a test pass.
7. Do not weaken or delete tests to get green. A strict `xfail` is removed only when the test really passes.
8. Keep changes small. After EVERY step run `python manage.py test`; only continue when it is green.

## Stop and ask the user (in Arabic) when
- a decision is needed (LLM choice, a design trade-off), an API key or account is needed, or Docker/Postgres is required but missing;
- the same test fails twice after fixes; a change to contracts/models/other modules is needed; or 3 roadmap tasks were completed.

## Definition of done for a task
Code + tests pass + roadmap checkbox ticked + one line added to the log in `docs/PROJECT_STATE.md` + local commit
(`git add -A` then `git commit -m "<module>: <what>"`). The user opens the Pull Request.
