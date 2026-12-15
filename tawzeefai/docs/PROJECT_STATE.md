# Project state (read at the start of every session; the agent appends to the log)

Last refreshed: 2026-12-12. Run `python manage.py status` for the live picture.

## Done
- Checkpoint 0/1: data (18 jobs, 75 CVs, bias set, handbook draft, 50 QA items), foundation (models, JWT/RBAC, audit, status machine,
  LLM wrapper with free chain, embeddings, contracts, Docker, CI, Streamlit shell).
- Module A code: validate, extract (hidden text), injection detector, parse, mask, ingest service, upload endpoint, UI upload.
- Every executable spec (B, C, D) is implemented: no `NOT_YET` marker is left and the suite is green.

## Decisions
- Stack: FastAPI, PostgreSQL + pgvector (SQLite for everyday local work), plain HTML/CSS/JS web UI served by the API, LangGraph orchestrator.
  Streamlit was removed in 0.2.0: one frontend only, at `http://localhost:8000/`.
- LLM: free only. `LLM_PROVIDERS=groq,gemini` (Groq gpt-oss-120b first, Gemini 3.8 Flash fallback), `fake` for development and CI.
- Scoring: weights 45/25/10/15/5 with `project_credit` 0.75, `title_word_matching` and `missing_must_have_cap` 55
  (config v5), evidence-aware credit. Tune on dev, report on test.
- Local machine: Windows, no Docker yet: SQLite locally; Postgres checks run in GitHub CI.

## Known gaps / risks
- The parser was measured on a real Groq run (2026-11-28: 0.998 skill recall and precision over 72 CVs, saved in
  `evaluation/results/parse_latest.json`). The six agents have not been run against a real provider yet (ROADMAP M7).
- The committed ranking and cost results predate scoring v4/v5 and the six-agent layer; re-run the evaluation scripts
  before quoting those numbers.
- RAG vector search needs PostgreSQL + pgvector (not available locally without Docker).
- Delivery repo: `github.com/abdodedo20005-hash/TawzeefAI`, main branch.

## Log (newest last; one line per finished task: date, task id, result)
- 2026-11-22: Copilot kit added (AGENTS.md, instructions, prompts, roadmap, status command).
- 2026-11-28: A2/A3 complete: Groq llm-check passed; full parser evaluation reached 0.998 skill recall and precision.
- 2026-11-28: A4/A5 complete: incomplete_cv is flagged and shown to HR; first-line mask fallback added.
- 2026-11-28: A6 complete: 75-CV PII mask scan reported 0 leaked CVs and 0 total leaks.
- 2026-11-28: B1/B2/B3 complete: deterministic alias-aware scoring, five-part rubric, verified evidence, and missing-must-have flags.
- 2026-11-28: B5 approved ranking cases; DEV passed 6/6, TEST reached 6/10 and remains below the 8/10 target.
- 2026-11-28: B6 complete: masked and unmasked bias runs produced 0.00 maximum score change for every tested attribute.
- 2026-12-07: B6 corrected. The 0.00 was real for the rubric (it is attribute-blind) but the README claimed unmasked deltas were visible, and no scorer in the run could produce one. `evaluation/reference_scorer.py` is the missing control: unmasked it shows 2.00-5.00 per attribute, masked 0.00 because its inputs are deleted. `tests/test_bias_experiment.py` locks both invariants.
- 2026-11-28: B7/B8/B9 complete: HR scoring/ranking/compare endpoints, approve/reject decisions, and Streamlit ranking UI are implemented and tested.
- 2026-11-28: C1 complete: handbook PDF and 50-question QA dataset build successfully.
- 2026-11-28: C4/C6 complete: chunk-grounded answer fallback, policy/job ask endpoints, chat UI, and RBAC tests are implemented.
- 2026-11-28: D1/D2/D3/D6 complete: atomic slot booking, console email isolation, booking/status API, UI booking, and status history tracker are implemented.
- 2026-11-28: X1/X2/X3 complete: four-fifth adverse-impact helper, skill-gap report, and fake/repeated-content CV detection with tests.
- 2026-11-28: F5: SQLite end-to-end journey test passes; Postgres execution remains blocked by unavailable Docker.
- 2026-12-05: 0.2.0: Streamlit UI removed; new web UI in `ui/` (login, candidate, employee, HR dashboard/ranking/interviews/audit,
  admin users/system) served by the API at `/`; Dockerfile and docker-compose serve that single frontend.
- 2026-12-05: F2/F3/F4 complete: `/hr/metrics`, the dashboard page, and the evaluation page reading `evaluation/results/`.
- 2026-12-05: scheduling hardened: past slots are refused, HR can open slots, `EMAIL_SENDER` selects console or Gmail delivery.
- 2026-12-05: security: failed-login throttling, production refuses the demo seed password and a short JWT secret.
- 2026-12-05: ingest: injection detector now also reads hidden PDF/DOCX text; masking no longer leaks a name from a CV header line
  and strips graduation years next to institutions.
- 2026-12-08: Supabase integration merged (PR #5 from `backend-connection`): profiles link to `auth.users` through
  `users.auth_uid`, candidate CVs live in the private `cvs` bucket with expiring links, and the hiring and role-management
  migrations land with it. Local SQLite mode is unchanged.
- 2026-12-08: scoring v4 (project credit 0.75, title-word matching, weights 45/25/10/15/5), then v5 (a missing must-have
  caps the total at 55, and the data_scientist and ml_engineer postings carry their real requirements). Config is v5.
- 2026-12-12: the screening step became a real multi-agent layer: six agents (parser, screening, ranking, bias auditor,
  policy, orchestrator), each with its own prompt, tools and validated output, one audit event per agent and
  `GET /applications/{id}/agents` for HR. See README section 5 and `docs/MULTI_AGENT.md`.
- 2026-12-12: two fixes: chat answer ordering in `ui/app.js` and job-question matching in `app/rag`.
- 2026-12-12: suite re-run on SQLite: 518 collected, 516 passed, 2 skipped.
- 2026-12-12: the login throttle keys on the socket address unless TRUSTED_PROXY is on, with two tests; the suite is now
  520 collected, 518 passed, 2 skipped.
