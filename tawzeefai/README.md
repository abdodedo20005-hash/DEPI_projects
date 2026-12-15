# TawzeefAI

An HR screening system: candidates apply and upload a CV, the system extracts, parses and masks it, scores it against the
job description with evidence for every point, and routes it to HR for a decision. HR never gets an automatic rejection,
employees get a policy assistant that answers from the company's own HR documents and cites the section, and every access
decision is written to an audit log. It is a graduation project, not a product: all data in the repository is synthetic.

## 1. What it is and who it is for

TawzeefAI is a FastAPI application with one server-rendered-by-JavaScript frontend (`ui/`) served by the same process. It is
built for three audiences inside one company: candidates (apply, upload, book an interview, ask what a role needs), employees
(ask HR policy questions), and HR/admin (dashboard, ranking with evidence, approve or reject with a reason, audit log, system
page). Everything runs locally with SQLite and no API key; PostgreSQL with pgvector and a free LLM provider are optional
upgrades for a real run.

## 2. Architecture and folder map

```
app/                the backend
  main.py           FastAPI app: routers, static UI mount, /health, lifespan (DB init, index build)
  config.py         Settings (pydantic-settings) read from environment / .env
  db.py             engine, session, init_db (SQLite or PostgreSQL + pgvector + FTS column + audit triggers)
  models.py         SQLAlchemy models: User, Job, Application, StatusHistory, CandidateProfile, Score,
                    InterviewSlot, Chunk, AuditLog
  schemas.py        request/response models for the routers
  contracts.py      the module contracts (parse_cv, mask_pii, score_candidate, answer_policy, validate_file, ...)
  security.py       password hashing, JWT, get_current_user, require_role, get_accessible_application
  audit.py          audit log writer (append-only in PostgreSQL)
  ratelimit.py      in-memory failed-login throttle
  status.py         roles, candidate statuses, the transition state machine
  role_workflow.py  final hire: HR confirmation, application update and role promotion in one transaction
  cv_storage.py     CV files: the local uploads folder, or the private Supabase bucket with expiring download links
  supabase_auth.py  Supabase access-token validation and the users.auth_uid link (Supabase mode only)
  llm.py            one LLM interface with fake / OpenAI-compatible (groq, gemini, openrouter) / anthropic providers,
                    retries, per-process call cap, disk cache, provider chain with automatic failover
  embeddings.py     hashed bag-of-words vectors (default) or a real sentence-transformers model
  seed.py           demo users, 18 jobs, two weeks of interview slots, the search index
  ingest/           validate.py, extract.py (PDF/DOCX text + hidden text layer), injection.py, parse.py,
                    fake_parser.py, mask.py, fake_detector.py, service.py (the ingest use case)
  scoring/score.py  the scoring rubric (evidence-aware skill credit, experience, projects, education)
  rag/              index.py (chunks), corpus.py (policy markdown), retrieve.py (four modes), answer.py, text.py
  agents/           the six agents: base.py (tools -> prompt -> model -> fallback), prompts.py, tools.py,
                    reports.py (validated outputs), parser_agent.py, screening_agent.py, ranking_agent.py,
                    bias_agent.py, policy_agent.py, orchestrator.py (order + hard rules + writes),
                    graph.py (LangGraph wiring, and the same nodes as a plain loop)
  scheduling/       slots.py (atomic booking), email.py (console or Gmail SMTP)
  routers/          auth, applications, hr, admin, jobs, rag, scheduling (+ cvs in Supabase mode)
ui/                 the frontend: index.html, app.js, styles.css, favicon.svg (no build step, no framework)
data/               synthetic data: jobs, CVs + metadata, bias variants, invalid files, handbook, policy corpus, config
evaluation/         measurement scripts and their committed results (evaluation/results/*.json)
tests/              pytest suite (528 tests collected)
scripts/            validate_data.py, secrets_scan.py, check_llm.py, project_status.py, build_handbook.py, build_qa.py,
                    build_hire_patterns.py, cv_factory.py
docs/               ROADMAP.md, PROJECT_STATE.md, DECISIONS.md, MULTI_AGENT.md, DEFENSE_MULTI_AGENT_AR.md,
                    MODULE_A_NOTES.md, CHECKPOINT2.md
```

Request flow for a CV: `POST /applications/{id}/cv` → `ingest/validate.py` (type, size, text layer, password) →
`ingest/extract.py` (visible + hidden text) → `ingest/injection.py` → `ingest/parse.py` (LLM or fake parser) →
`ingest/mask.py` → `agents/` (six agents: parse, screen, rank, audit bias, check policy, route) → `Score`,
`StatusHistory`, `AuditLog`.

## 3. Features by role

**Candidate** (`/applications`, `/jobs`)
- Apply to a job, upload a PDF/DOCX CV, follow every status change with a timeline, book a free interview slot.
- Ask what a role needs ("which role needs OpenCV?"); answers come from the job descriptions only.
- Sees only their own applications; another candidate's application answers 404.

**Employee** (`/policy`)
- Ask HR policy questions in Arabic or English; every answer cites the document and section, and questions outside the
  policy are refused with a request to contact HR.

**HR** (`/dashboard`, `/ranking`, `/calendar`, `/audit`)
- Dashboard: totals, funnel by status, applications per day, median and average hours to interview, flag counts.
- Ranking per job with the score breakdown, the evidence quote behind each point, flags (missing must-have, duplicate,
  suspicious), approve or reject (a rejection requires a written reason), and personal data on demand (audited).
- Interview calendar: open slots, booked interviews; open a new slot.
- Audit log filtered by action, newest first, including denied access attempts.

**Admin** (HR plus `/users`, `/system`)
- Create users and roles; rebuild the search index; see the search index size and the latest evaluation results
  (ranking, RAG, bias, parse, mask, policy, cost and latency).

## 4. The RAG and policy system

**Corpus.** `data/knowledge/policy/` holds twelve HR policy documents for a fictional demo employer ("Nile Bloom
Technologies", stated in a blockquote at the top of each file, stripped before indexing):

| File | Area |
|---|---|
| `01-employee-handbook.md` | company, working hours, contracts, probation, pay cycle, whistleblowing |
| `02-leave-and-attendance.md` | annual, sick, marriage, bereavement, unpaid leave, carry-over |
| `03-remote-and-hybrid-work.md` | hybrid contracts, remote days, equipment, working hours across time zones |
| `04-expenses-and-travel.md` | expense limits, mileage, hotels, meals, business class rules, approvals |
| `05-code-of-conduct.md` | conflicts of interest, gifts, harassment, social media, outside work |
| `06-benefits-and-insurance.md` | medical, life, retirement, wellness allowance, part-time pro-rating |
| `07-performance-and-promotion.md` | goals, ratings, bonus, salary review, promotion process |
| `08-grievance-and-discipline.md` | grievance steps and timelines, investigation, warnings, gross misconduct |
| `09-resignation-and-offboarding.md` | notice periods, garden leave, final pay, equipment return, references |
| `10-data-protection-and-privacy.md` | lawful basis, retention, candidate data, subject access, breaches |
| `11-health-and-safety.md` | duties, incident reporting, evacuation, first aid, remote-work safety |
| `12-it-and-acceptable-use.md` | accounts, devices, passwords, monitoring, prohibited use, lost devices |

**Chunking** (`app/rag/corpus.py`). One chunk per paragraph or table block, never cut mid-sentence, maximum 700 characters.
Every chunk keeps its heading path, e.g. `02-leave-and-attendance > 2. Annual leave > 2.2 Carry-over`, so a citation names
the exact section. A markdown table stays with its header row and is split every 10 rows. The twelve documents produce 181
chunks; the index also keeps the older handbook PDF (76 chunks), the job descriptions (141) and the hire patterns (12).

**Retrieval** (`app/rag/retrieve.py`) has four settings, all reported side by side by the evaluation:

| Mode | What it does |
|---|---|
| `vector` | cosine over embeddings only |
| `hybrid` | vector + full-text keyword search merged with reciprocal rank fusion (k=60) |
| `hybrid_filter` | hybrid restricted to the right document types (and job, for job questions) |
| `hybrid_filter_rerank` | hybrid_filter, then a rerank that rewards question coverage and section-title matches |

Query terms are expanded with an alias table (`app/rag/text.py`: vacation/pto/holiday → annual leave, quit → resignation,
notice → notice period, bonus → annual bonus, ...) so an English or Arabic paraphrase still lands on the right section.

**Answering** (`app/rag/answer.py`). The answer is extracted from the retrieved chunks, never generated from outside
knowledge: the 1-2 sentences that best cover the question, tables rendered as readable `Label: Column: value` lines, and
the citation set to the chunk's document and section. Three gates decide *before* any LLM is involved:
a question whose rarest term appears nowhere in the corpus is refused as off-topic; more than 34% of its terms unknown to
the collection is refused (`MISSING_MAX`); the best chunks must cover at least half the question (`COVERAGE_MIN`). A refusal
names HR and follows the question's language (English or Arabic). If a real LLM is configured it may rewrite the answer but
can only confirm or refuse, never invent: a "not found" from the gates is final.

**Question bank.** `evaluation/data/policy_questions.json`: 97 questions, 85 answerable across 13 areas, each naming the
document and section that must be cited plus the key facts the answer must contain, and 12 deliberately unanswerable ones
(company car, office dogs, stock options, sabbaticals, childcare vouchers, MBA tuition, relocation, internships, career
break, parking, housing allowance, yachts).

**Measured** (`python -m evaluation.run_policy --all-modes --save`, 2026-12-12, saved to
`evaluation/results/policy_<date>.json`, fake embeddings):

| Setting | Answer accuracy | Citation accuracy | Answered | Refusal accuracy |
|---|---|---|---|---|
| vector | 0.553 | 0.553 | 0.847 | 1.000 |
| hybrid | 0.647 | 0.647 | 0.941 | 1.000 |
| hybrid_filter | 0.741 | 0.788 | 0.941 | 1.000 |
| **hybrid_filter_rerank (production)** | **0.847** | **0.871** | **0.965** | **1.000** |

All twelve unanswerable questions are refused at every setting, which is what the refusal column of 1.000 means: the
gates, not the model, decide that a question is off-topic.

Per area at the production setting, from the 2026-12-05 run: privacy 1.0, safety 1.0,
IT 1.0, benefits 0.875, remote 0.875, grievance 0.857, conduct 0.833, leave 0.778, performance 0.714, handbook 0.667,
resignation 0.571, expenses 0.50. The remaining misses are sentence-level (the right section is retrieved but the wrong
sentence inside it is quoted).

**Paraphrase set (how people actually type).** `evaluation/data/policy_paraphrases.json` holds 88 questions in the
wording an employee would really use: 74 answerable, three to four phrasings per area across all twelve policy documents,
in Arabic and English, plus the 14 unanswerable ones. A positive passes when the answer is found, cites the expected
document and section, and carries the expected fact; a negative passes when it is refused with no source.

`python manage.py eval-policy` runs them through the real answer path and prints pass or fail per question with the
reason, then per topic, per language and the totals, and exits 1 if a question the policy does not cover is answered.
`--topic leave`, `--lang ar`, `--id resign-ar-3` narrow it, `--save` writes `evaluation/results/policy_paraphrases_<date>.json`.

| Topic | Passed | Topic | Passed |
|---|---|---|---|
| leave | 8/8 | grievance | 6/6 |
| hours | 5/6 | resignation | 6/6 |
| remote | 6/6 | privacy | 6/6 |
| expenses | 6/6 | safety | 6/6 |
| conduct | 6/6 | IT | 6/6 |
| benefits | 6/6 | **unanswerable (must refuse)** | **14/14** |
| performance | 6/6 | **total** | **87/88** |

English 43/44, Arabic 44/44. The set scored 52/88 before this work and 87/88 now. The one remaining failure is
`hours-en-3` ("when is payday"): it finds the right document and the wrong section, citing 4.3 Salary review instead of
4.1 Pay cycle, because both sections talk about pay dates and the two scores are a thousandth apart. It is a known
failure, not a refusal, and the honest fix is a "pay date" concept in the lexicon rather than a threshold change.

**How a question is matched.** Two layers, and the order matters. The deterministic layer is a phrase map and an
Arabic-to-English lexicon: `paid time off`, `days off` and `pto` become annual leave, `شهادة خبرة` becomes reference,
`الشغل من البيت` becomes home workstation, `كام يوم في الأسبوع` becomes hybrid days per week, and about 200 single words
map the same way. The optional layer is the LLM rewrite, which only adds recall. Ranking then picks the document first,
scoring each of the twelve documents from its own title and heading lines against the question's own words (idf-weighted,
so `harassment` or `payday` counts and `get` or `days` does not), and only then orders sections inside the winning
document; a heading match outweighs a body match, and the rewrite is a rounding term. The refusal gate is untouched by
all of this and stays authoritative in one direction: a confident model cannot turn an uncovered question into an
answer, and a full-coverage hit cannot be refused by a model that says "not found".

The older handbook evaluation (`python -m evaluation.run_rag --split test`, 40 questions from `evaluation/data/qa.json`,
2026-12-12) is kept and measured separately so the two corpora never mix:

| Setting | hit@3 | Citation | Key facts | Answered | Not-found | Job top-1 | Job top-3 |
|---|---|---|---|---|---|---|---|
| vector | 0.72 | 0.56 | 0.40 | 0.84 | 1.00 | 0.70 | 0.80 |
| hybrid | 0.88 | 0.72 | 0.56 | 0.92 | 1.00 | 0.90 | 1.00 |
| hybrid_filter | 1.00 | 0.84 | 0.64 | 0.84 | 1.00 | 0.90 | 0.90 |
| **hybrid_filter_rerank (production)** | **1.00** | **0.84** | **0.68** | **0.84** | **1.00** | **0.90** | **1.00** |

Retrieval stops being the bottleneck on this set: hit@3 is 1.0 at both filtered settings. The loss that remains is in
turning the right section into the right sentence, which is what keeps key facts at 0.68. The filter is not a free win
either: it answers fewer questions than plain hybrid (0.84 against 0.92) and costs one job top-3 case, while gaining on
citation and key facts. Production runs `hybrid_filter_rerank`; its answered rate of 0.84 is below plain hybrid, and that
is the trade-off to know when reading this table.

## 5. The six agents

The screening step (everything that happens after a CV is parsed and masked) is a multi-agent system: five specialist
agents, each with its own role, its own system prompt, its own tools and one validated output shape, coordinated by an
orchestrator over one shared state.

| Agent | The question it answers | Its tools | Its output |
|---|---|---|---|
| Parser | what is in this CV? | `read_masked_profile` | `ParserOutput` |
| Screening | is this CV safe and honest to screen automatically? | `read_profile_flags`, `scan_text_for_hidden_instructions`, `is_duplicate_cv` | `ScreeningOutput` |
| Ranking | how well does this candidate fit this job, and what should happen next? | `read_rubric_score`, `read_job_requirements`, `shortlist_threshold` | `RankingOutput` |
| Bias Auditor | did the masking hold, and does the recommendation rest on job-relevant evidence? | `list_identity_fields`, `find_identity_leaks`, `read_rubric_score` | `BiasAuditOutput` |
| Policy | does the company's own policy allow this decision? | `search_policy` (RAG over `data/knowledge/policy`) | `PolicyCheckOutput` |
| Orchestrator | what runs when, and what may the answers change? | the five agents, `can_transition`, the audit log | the route: `shortlisted` or `hr_review` |

**Why this is multi-agent and not a pipeline.** Each agent collects its own evidence with its own tools, sends its own
prompt, and must answer in its own Pydantic schema (`app/llm.py::complete_json` validates it). The orchestrator's
behaviour depends on what comes back: a `suspicious` verdict from the Screening agent changes the path, and an `hr_review`
recommendation from any agent changes the route. A pipeline computes the same thing every time whatever its steps said;
here a different answer from an agent produces a different outcome.

**The four rules are code, not prompt text** (`app/agents/orchestrator.py`), so a model that ignores its prompt cannot
break them:

1. the route is `shortlisted` only when the threshold rule and every agent agree; one agent asking for a human is enough
   to send the case to `hr_review`;
2. a CV the ingest layer flagged (`possible_injection`, `hidden_text`, `duplicate_cv`) is halted right after the Screening
   agent: the Ranking, Bias and Policy agents never run, so the suspicious text is never read as a job application, and
   the case is not even scored;
3. `rejected` is not reachable from the pipeline. Only HR can reject, and only with a written reason (`app/status.py`);
4. every status change goes through `can_transition` and is written to `status_history` and to the audit log, with one
   `agent_report` event per agent, and everything happens in the caller's single transaction.

The numeric score never comes from a model: `app/scoring/score.py` computes it deterministically and the Ranking agent is
given that result to explain. The bias auditor is told which identity fields the original CV contained, as **field names
only**; it never receives a name, a place or a university, so nothing can leak into a prompt or into the audit log.

**When there is no model** (`LLM_PROVIDER=fake`, no key, a rate limit, or an answer that does not match the schema) every
agent falls back to its own deterministic rule and produces the same output shape, so the pipeline always completes. Each
report records `used_llm`, and the demo prints it, so a run without a model can never be mistaken for a model run.

**Cost.** Five model calls per CV, each a small JSON object (the prompts carry the masked CV and the rubric result, never
the raw document). `LLM_MAX_CALLS` in `.env` still caps a process, and the disk cache (`LLM_CACHE_DIR`) makes a repeated
evaluation free.

**See it run.**

```
python manage.py agents          # three sample CVs, no key needed: prints every agent's report and the route
python manage.py agents 17 73    # pick the CV numbers you want
```

The same reports are available over the API for HR: `GET /applications/{id}/agents` returns the orchestrator decision and
the five agent reports, and the audit log keeps the same rows under the action `agent_report`.

**Files.** `app/agents/reports.py` (the validated outputs), `prompts.py` (one prompt per agent), `tools.py` (the tools),
`base.py` (the run loop: tools, prompt, model, fallback), `parser_agent.py`, `screening_agent.py`, `ranking_agent.py`,
`bias_agent.py`, `policy_agent.py`, `orchestrator.py` (the sixth agent: order, hard rules, database writes), `graph.py`
(LangGraph wiring plus the plain-loop fallback). `docs/MULTI_AGENT.md` walks through one candidate end to end.

## 6. Scoring and ranking

`data/config/scoring_config.json` (version 5) holds the weights and every rule:

| Component | Weight | How it is scored |
|---|---|---|
| must_have | 45 | average credit over the job's must-have skills |
| experience | 25 | `min(1, relevant_years / job.min_years)`, counting only roles related to the job |
| nice_to_have | 10 | same credit rule over optional skills |
| projects | 15 | 0 for none relevant, 0.5 for one, 1.0 for two or more |
| education | 5 | 0.5 for a bachelor-level degree + 0.5 for a matching field |

Skill credit is evidence-aware: 1.0 when the skill (or an alias) appears in a project or a work bullet, 0.5 when it is only
listed in the skills section, 0 when it is absent. A skill demonstrated in a project earns `project_credit` (0.75) of what
it earns in a job, so coursework never counts as work, and `title_word_matching` counts a role as relevant experience when
its title shares a word with the posting. A missing mandatory skill adds the flag `missing_must_have:<skill>`, subtracts 15
points and caps the total at `missing_must_have_cap` (55), so the candidate cannot clear the 60 shortlist bar while keeping
its place among the non-qualified; it never removes the candidate. `semantic_matching` (an optional embedding fallback for
skills that are described but never named) exists but is off: it did not improve the dev ranking.

Version history, all recorded in the config's own `notes`: v3 was the first measured rebalance, v4 added project credit and
title-word matching and moved the weights to 45/25/10/15/5, and v5 added the missing-must-have ceiling after the v4 run
showed a CV missing one mandatory skill still clearing the bar for 10 of the 12 postings.

The synthetic CV pool has nine quality tiers (12 CVs each for strong, average, keyword_stuffed and weak; 6 for
missing_mandatory; 6 each for fresh_grad, overqualified and career_changer; 3 prompt-injection CVs). "keyword_stuffed"
means every skill is listed and none is demonstrated, and evidence-aware credit is what keeps it below a real candidate.

**Masking** (`app/ingest/mask.py`) removes names, emails, phone numbers, addresses, national IDs, dates of birth, marital
status, gender, nationality and graduation years before scoring, so the score cannot move when a protected attribute
changes. The bias experiment (`python -m evaluation.run_bias`) scores the base CV and 60 single-attribute variants with
two scorers and reports both:

* `worst` - the project's own rubric. It is attribute-blind by construction (it reads skills, evidence, years, projects and
  the degree field, never a name, a date of birth, a governorate or an institution), so it reports **0.00 in both modes**.
  That is the invariant `tests/test_bias_experiment.py` guards, and it is the number on the slides.
* `reference` - the naive screener in `evaluation/reference_scorer.py`, which reads exactly the fields masking deletes
  (prestige, graduation recency, age, governorate, marital and military status, name). Unmasked it moves: governorate 5.00,
  university 4.00, year of birth 4.00, military status 4.00, marital status 3.00, name gender 2.00, name style 2.00. Masked
  it reports 0.00 because its inputs are gone. That is the control that shows what masking protects against.

The weights in the reference screener are illustrative, not fitted: the point is the signal a naive screener reads, not a
prediction of any employer's behaviour.

**Ranking** (`python -m evaluation.run_ranking --split dev|test`) runs the real pipeline (extract → parse → mask → score)
over `evaluation/data/ranking_cases.json`: **dev 6/6, test 8/10 on config v5, re-measured on 2026-12-12**. The two
remaining test cases have expected orders the case file itself marks as DRAFT and contradicting the tier rationale.
Weights are tuned on dev only; the dev split is saturated (6/6 under every setting tried), which is why the v3 rebalance
was chosen on principle and measured on test, and why v4 and v5 were measured on test afterwards without retuning on it.
Quote the date with the number: the result files are dated, and a weight change makes an older file a measurement of a
rubric that no longer exists.

## 7. Security

- **Auth**: OAuth2 password flow, JWT HS256, 60-minute expiry, bcrypt password hashing (12 rounds). The role always comes
  from the database row, never from the token. `APP_ENV=production` refuses to start with the development `JWT_SECRET` or
  `SEED_PASSWORD`.
- **RBAC**: `require_role(...)` on every route, with every denial written to the audit log. `tests/test_security_review.py`
  sweeps all 39 route entries for 401 without a token and for a forged token, checks a role matrix (candidate/employee/hr/admin)
  over the 35 protected routes, and fails when a new route is added without a row in that matrix.
- **IDOR**: application routes go through `get_accessible_application`. HR/admin see any application; a candidate sees only
  their own; another candidate's application answers 404 (not 403) so its existence is not revealed, and the attempt is
  audited as `access_denied` with reason `not_owner`. An employee is refused with 403.
- **Login throttling**: failed attempts are counted per (email, client IP) in a sliding window (`LOGIN_MAX_ATTEMPTS`=10,
  `LOGIN_WINDOW_SECONDS`=300) and refused with 429 + `Retry-After`; a successful login clears the counter. Disabled when
  `APP_ENV=test`. The key is the client address, and `X-Forwarded-For` is only trusted when `TRUSTED_PROXY` is on, so a
  client cannot mint a fresh counter by rotating that header. The limiter is in-process; a multi-worker deployment needs a
  shared store behind the same interface.
- **Masking**: see section 6. Personal data is only returned with `include_pii=true` (HR/admin) and that view is audited.
- **Prompt-injection detection** (`app/ingest/injection.py`): deterministic rules (English and Arabic) over both the visible
  text and the hidden text layer of PDF/DOCX files. A CV with `possible_injection` or `hidden_text` can never be
  shortlisted automatically; it goes to `hr_review`.
- **Upload limits**: 5 MB (`MAX_UPLOAD_MB`), read as limit+1 byte so a large file is never fully buffered; extension and
  MIME checked; PDF/DOCX only; encrypted PDFs, scanned PDFs with no text layer, empty and corrupt files are refused with a
  machine-readable code (`empty_file`, `corrupt_pdf`, `wrong_file_type`, `unsupported_extension`, `password_protected`,
  `no_text_layer`, `too_large`).
- **Secrets scan**: `python scripts/secrets_scan.py` looks for provider key shapes and private-key blocks across the repo
  (placeholders in `.env.example` are allowed) and runs in CI; `tests/test_security_review.py` runs the same scan, so a
  committed key fails the suite.
- **Audit log**: append-only in PostgreSQL (a trigger refuses UPDATE, DELETE and TRUNCATE); every decision, denial, PII view
  and status change is recorded.

## 8. Evaluation and cost/latency

| Command | What it measures | Output |
|---|---|---|
| `python -m evaluation.run_parse [--limit N]` | parser skill recall/precision against planted ground truth, overall and per pool (needs a real LLM) | `evaluation/results/parse_latest.json` |
| `python -m evaluation.run_rag [--split dev\|test]` | handbook retrieval and answers: hit@3, citation, key facts, answered, not-found, job top-1/3 | `evaluation/results/rag_<split>_<date>.json` |
| `python -m evaluation.run_policy [--mode M] [--all-modes] [--save]` | policy assistant: answer, citation, refusal | `evaluation/results/policy_<date>.json` |
| `python manage.py eval-policy` | policy Q&A on spoken Arabic and English paraphrases, plus the refusals | `evaluation/results/policy_paraphrases_<date>.json` |
| `python -m evaluation.run_ranking [--split dev\|test]` | ranking cases passed | `evaluation/results/ranking_<split>_<date>.json` |
| `python -m evaluation.run_bias [--no-mask]` | score change per protected attribute, rubric and naive reference control | `evaluation/results/bias_*.json` |
| `python -m evaluation.run_mask_leak` | planted PII still visible after parsing and masking | `evaluation/results/mask_leak_latest.json` |
| `python -m evaluation.run_adverse_impact [--save]` | four-fifths rule over selection rates, rubric and naive control | printed, `evaluation/results/adverse_impact_<date>.json` with `--save` |
| `python -m evaluation.run_cost [--limit N] [--job ID]` | latency per stage, estimated tokens and cost per CV | `evaluation/results/cost_latency_<date>.json` |

**Clear `.llm_cache` before you measure.** The disk cache is not invalidated when the parser or the scoring code changes,
so a stale cache silently reproduces the old numbers and makes a re-measurement look like a result. Every figure in this
section was measured with the cache cleared.

Measured on 20 CVs (`run_cost`, 2026-12-12, config v5): median 10,630 ms per CV, p95 14,996 ms, about 767 tokens per
CV, total about $0.0015 at an assumed $0.10 per million tokens. The pipeline is longer than when the earlier figure of
roughly 200 ms was taken: about five model calls now sit in the path of every CV, where that figure measured a parse and a
score with the fake parser. Tokens are estimated from character counts (the LLM wrapper does not report provider usage) and
the price is a constant in the script, so treat the money column as an order of magnitude, not an invoice. The System page
shows the latest run as a card with the per-CV table.

## 9. Setup

**Python 3.12 (64-bit) is required.** It is what the Dockerfile (`python:3.12-slim`) and CI use, and it is the
interpreter the suite was last run against. Build the venv below with it; do not use a newer major release.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows;  source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt
copy .env.example .env            # then edit .env
python manage.py seed             # demo users, 18 jobs, interview slots, search index
python manage.py api              # http://localhost:8000/
```

`.env.example` points `DATABASE_URL` at PostgreSQL because that is the full setup. For a first run with no database server,
comment that line out: the code default is `sqlite:///./dev.db` and everything works the same way, except that three
PostgreSQL-only tests are skipped.

`requirements.txt` is what the app needs to run (FastAPI, uvicorn, SQLAlchemy, psycopg, pgvector, pydantic, PyJWT,
bcrypt, pypdf, python-docx, pdfplumber, pillow, langgraph, the OpenAI SDK used by the free provider presets). Pillow is
there because pdfplumber depends on it. `requirements-dev.txt` adds the test and build tooling on top of that file
(pytest, reportlab for the handbook PDF and the PDF test fixture), and it is what CI installs. `requirements-ml.txt` adds
the optional pieces (sentence-transformers for real embeddings, anthropic).

Environment variables (read by `app/config.py`; the common ones are also listed in `.env.example`):

| Variable | Meaning | Default |
|---|---|---|
| `APP_ENV` | `dev`, `test` or `production` (production refuses development secrets) | `dev` |
| `DATABASE_URL` | SQLAlchemy URL; SQLite locally, PostgreSQL for pgvector | `sqlite:///./dev.db` |
| `DB_PASSWORD` | password for the compose PostgreSQL service (used by `docker-compose.yml` only) | none |
| `JWT_SECRET` | token signing secret, at least 32 characters in production | `dev-only-change-me` |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` |
| `JWT_EXPIRE_MINUTES` | token lifetime | `60` |
| `BCRYPT_ROUNDS` | password hashing cost | `12` |
| `SEED_PASSWORD` | password given to every demo account | `ChangeMe123!` |
| `LOGIN_MAX_ATTEMPTS` | failed logins allowed per IP+email inside the window | `10` |
| `LOGIN_WINDOW_SECONDS` | sliding window for the throttle | `300` |
| `TRUSTED_PROXY` | trust `X-Forwarded-For` for the client address, only behind a proxy you control | `0` |
| `MAX_UPLOAD_MB` | largest CV accepted | `5` |
| `UPLOAD_DIR` | where uploaded files are written | `uploads` |
| `EMAIL_SENDER` | `console` (prints) or `gmail` (SMTP) | `console` |
| `GMAIL_USER`, `GMAIL_APP_PASSWORD` | Gmail account and 16-character app password | empty |
| `GMAIL_SMTP_HOST`, `GMAIL_SMTP_PORT` | SMTP endpoint | `smtp.gmail.com`, `587` |
| `LLM_PROVIDER` | `fake` (rule-based sample parser), `anthropic`, `openai` | `fake` |
| `LLM_PROVIDERS` | ordered free-provider chain, e.g. `groq,gemini` (takes precedence) | empty |
| `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL` | single-provider settings | empty |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq preset | empty, `openai/gpt-oss-120b` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini preset (the OpenAI-compatible endpoint needs the exact id) | empty, `gemini-flash-latest` |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | OpenRouter preset | empty |
| `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` | single fallback used when the primary fails | empty |
| `LLM_TIMEOUT_S` | request timeout per call | `60` |
| `LLM_MAX_RETRIES` | short retries on per-minute rate limits | `2` |
| `LLM_MAX_CALLS` | stop after this many calls per process (0 = unlimited) | `0` |
| `LLM_CACHE_DIR` | folder for a disk cache of LLM answers | empty |
| `LLM_TEMPERATURE` | number, or empty for the provider default | `0` |
| `LLM_REASONING_EFFORT` | sent to OpenAI-compatible providers, dropped if unsupported | `low` |
| `FAKE_EMBEDDINGS` | `true` = hashed bag-of-words vectors, `false` = real model | `true` |
| `EMBEDDING_MODEL`, `EMBEDDING_DIM` | real embedding model and its dimension | `BAAI/bge-m3`, `1024` |
| `TEST_DATABASE_URL` | test-suite database; set it to PostgreSQL to run the whole suite there | empty (SQLite in memory) |

## 10. `manage.py` commands

| Command | What it does |
|---|---|
| `python manage.py up` | start the PostgreSQL service with `docker compose up -d db` |
| `python manage.py down` | stop the compose services |
| `python manage.py all-up` | `docker compose up --build` (database + API + UI) |
| `python manage.py seed` | create demo users, 18 jobs, two weeks of interview slots, and build the search index |
| `python manage.py api` | run the API and the UI on `http://localhost:8000/` with reload |
| `python manage.py ui` | alias of `api` (one process serves both) |
| `python manage.py test` | `pytest -q` |
| `python manage.py data` | validate every dataset (`scripts/validate_data.py`) |
| `python manage.py llm-check` | one tiny real request to prove the configured LLM key works (refuses to pretend) |
| `python manage.py index` | rebuild the RAG search index |
| `python manage.py agents` | run the six-agent pipeline on sample CVs and print every agent's report (no key needed) |
| `python manage.py status` | branch, changes, tests, data and roadmap status |

## 11. Running the UI and the demo logins

`python manage.py api`, then open `http://localhost:8000/` (API docs at `/docs`, health at `/health`). The API serves
`ui/` itself: one command, one port, no build step.

Demo accounts, all with the password in `SEED_PASSWORD` (default `ChangeMe123!`):

| Email | Role | Lands on |
|---|---|---|
| `candidate1@tawzeef.example.com` | candidate | My applications |
| `candidate2@tawzeef.example.com` | candidate | My applications |
| `employee@tawzeef.example.com` | employee | HR policy Q&A |
| `hr@tawzeef.example.com` | hr | Dashboard |
| `admin@tawzeef.example.com` | admin | Dashboard |

## 12. Docker and docker-compose

`Dockerfile`: `python:3.12-slim`, `pip install -r requirements.txt`, copy the repo, expose 8000, run
`uvicorn app.main:app --host 0.0.0.0 --port 8000`. It installs the runtime requirements only, runs as the unprivileged
user `app`, and declares a `HEALTHCHECK` on `/health`, so `docker ps` reports the container as healthy or not.
`.dockerignore` keeps `.env`, `.venv`, `dev.db`, `.git`, caches, `uploads` and `data/bias` out of the image; the 75
synthetic CVs are included so a container can parse them.

`docker-compose.yml` has two services: `db` (`pgvector/pgvector:pg16`, password from `DB_PASSWORD`, a `pg_isready`
healthcheck, `pgdata` volume) and `api` (build `.`, `env_file: .env`, `DATABASE_URL` pointing at `db`, waits for the
database to be healthy, publishes 8000, `uploads` volume).

```bash
copy .env.example .env    # set DB_PASSWORD, JWT_SECRET, SEED_PASSWORD
docker compose up --build
```

**SQLite in a container needs a path the app user can write.** When the mount point does not exist in the image, Docker
creates a fresh named volume root-owned, so `-e DATABASE_URL=sqlite:////data/dev.db -v mydata:/data` stops at start-up
with `sqlite3.OperationalError: unable to open database file`. Mount the volume on `/srv/uploads`, which the Dockerfile
creates and gives to the app user, and keep the file there:
`-e DATABASE_URL=sqlite:////srv/uploads/dev.db -v tawzeefai_uploads:/srv/uploads`. The compose setup above is not
affected: PostgreSQL initialises its own `pgdata` volume.

CI's `docker-smoke` job does exactly this with a generated `.env`, waits for `/health`, seeds, logs in as HR and asserts a
candidate is refused on `/hr/ping`.

## 13. PostgreSQL and pgvector

Set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/tawzeefai`. On standalone PostgreSQL, `init_db` creates the `vector`
extension, the `chunks.embedding` column, a generated `tsvector` column for keyword search, and the audit-log triggers that
make the log append-only. Retrieval uses the same code on both engines (cosine in Python over a few hundred chunks);
pgvector is what makes it a real vector search at scale.

The whole suite runs on PostgreSQL by setting `TEST_DATABASE_URL=postgresql+psycopg://...`; two tests that need
PostgreSQL are skipped on SQLite. CI runs the `test` job against a `pgvector/pgvector:pg16` service.

### Using a Supabase project

The browser signs in through Supabase Auth. FastAPI validates the access token and loads the current role
from the PostgreSQL profile. Profiles keep their integer IDs for application foreign keys and link to
Supabase through `users.auth_uid`. Candidate CV files are stored in the private `cvs` bucket. FastAPI issues
download links that expire after 120 seconds.

From the repo root, inspect the linked project and preview the migrations before applying them:

```bash
supabase link --project-ref <project-ref>
supabase db query --linked --file scripts/supabase_audit.sql
supabase db push --linked --dry-run
supabase db push --linked
supabase migration list --linked
```

The baseline is for a project without TawzeefAI tables. Existing application tables need a reviewed
baseline or a data-preserving migration. The backend does not run DDL in Supabase mode. Authenticate
the CLI using the Supabase account that has access to the project.

Configure these values in your deployment's secret settings or in an ignored `.env.supabase.local`:

| Setting | Value |
|---|---|
| `SUPABASE_URL` | Project URL from the dashboard |
| `SUPABASE_PUBLISHABLE_KEY` | Publishable key or legacy `anon` key |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend secret key or legacy `service_role` key |
| `DATABASE_URL` | SQLAlchemy `postgresql+psycopg://` URL for a login inheriting `tawzeef_runtime`, using SSL |

Create the dedicated PostgreSQL login as the database administrator with membership in
`tawzeef_runtime` and a generated password. For a persistent backend on IPv4, use the **Session pooler**
host and port from the dashboard with `<login>.<project-ref>` as the username. Set the **Site URL** to the
deployed application's origin and allow the application's redirect URL in Supabase Auth. Enable email
confirmation for public signup. Admin-created accounts use the secure server API, and administrators
are responsible for verifying the staff email before create.

On Windows, to use the alternate local profile:

```powershell
$env:TAWZEEFAI_ENV_FILE = ".env.supabase.local"
python manage.py api
```

| Role | Application access |
|---|---|
| Candidate | Own profile, applications, bookings, and CVs. CVs attached to an application are retained. |
| Employee | Own profile and employee policy assistant. |
| HR | Recruitment, candidate reviews, interviews, final hiring confirmation, and private CV reads. |
| Admin | HR capabilities, role assignment, user management, system tools, and deletion of unattached CVs. |

An admin can assign any of the four roles through the Users page. HR can confirm a final hire from
the application review once the candidate is shortlisted or further along. Approval, shortlisting
and interview booking leave the candidate's role untouched. Final confirmation records the hire,
updates the application and promotes the candidate to employee in the same transaction. Repeating
the same confirmation returns the existing result. The audit log records both roles and the actor,
plus the application ID for a hire.

To bootstrap the first admin, have the intended administrator register and verify their email. A
database administrator can then run the following in the Supabase SQL Editor, replacing the UUID
with that verified user's ID from **Authentication → Users**:

```sql
UPDATE public.users AS u
SET role_id = r.id, role = r.name, updated_at = now()
FROM public.roles AS r, auth.users AS a
WHERE a.id = '00000000-0000-0000-0000-000000000000'
  AND a.email_confirmed_at IS NOT NULL
  AND u.auth_uid = a.id
  AND r.name = 'admin'
RETURNING u.id, u.role;
```

Expect one returned row. The demo seed command is reserved for standalone local mode. Use
`scripts/test_supabase_db.sql` and `scripts/test_hiring_db.sql` on a separate migrated test database to
exercise Auth profile triggers, database permissions, Storage RLS and role transitions in transactions
that roll back the test rows.

## 14. Testing

```bash
python manage.py test          # pytest -q
python manage.py data          # dataset validation (also inside the suite)
python scripts/secrets_scan.py # no committed secrets (also inside the suite and in CI)
```

**528 tests collected: 526 passed, 2 skipped** (the two need a real PostgreSQL). What is covered:

| Area | Tests | Examples |
|---|---|---|
| ingest | 227 | validation codes, extraction, hidden text, injection, parsing, masking, upload API |
| RAG | 46 | chunk structure, policy bank quality gate, citations, refusals, job ranking |
| scoring | 10 | skill credit, evidence quotes, breakdown, flags |
| scheduling | 6 | atomic booking, double booking, past slots |
| agents | 29 | the six agents (each schema, each fallback, each tool), the orchestrator's halt paths, the never-reject rule, status transitions, audit, the agent trace endpoint |
| root | 202 | auth, RBAC, IDOR, security review, contracts, journey, metrics, hardening, data validation, LLM chain, the login-throttle key |

CI (`.github/workflows/ci.yml`) runs two jobs: `test` (pgvector service, `validate_data.py`, `secrets_scan.py`, `pytest`)
and `docker-smoke` (compose build, health wait, seed, login, RBAC check).

## 15. Known limits and what is not verified here

- **No real Docker run.** The Dockerfile, `.dockerignore` and `docker-compose.yml` were read and linted (YAML parses,
  service and volume references are consistent), but no Docker daemon was available: the image build and `compose up`
  are unverified. CI runs them.
- **No real PostgreSQL run.** The PostgreSQL path (extension, `tsvector`, audit triggers, pgvector column) is implemented
  and exercised in CI only; locally two tests skip. Treat "works on PostgreSQL" as CI-verified, not machine-verified.
- **The RAG numbers use the fake embeddings; the parser number does not.** The policy and handbook figures in section 4
  come from the hashed bag-of-words vectors, so they are an honest lower bound for a real embedding model, not a
  measurement of one. The parser figure in `evaluation/results/parse_latest.json` (0.998 skill recall and precision over
  72 CVs) came from a real Groq run on 2026-11-28, which is why `python -m evaluation.run_parse` refuses to run under the
  fake provider. Split by pool, that run scored 0.995 on the 30 test CVs, 1.000 on the 24 dev CVs the prompt was tuned on,
  and 1.000 on the 18 edge CVs, whose years error is the highest of the three (0.44 years, as expected for career changers
  and fresh graduates); `run_parse` now writes that split itself. The result files do not record their provider, so check
  the date against `docs/PROJECT_STATE.md`.
- **Live Gmail send is unverified.** The Gmail sender is implemented behind the same interface as the console sender; a
  real send needs a Google app password.
- **The six agents have now run on a real model, but their answer quality is not measured.** The whole pipeline ran
  end to end on the configured provider (Groq, `LLM_PROVIDERS=groq,gemini`) over the 20 CVs of the cost run on
  2026-12-12: median 10.6 s and p95 15.0 s per CV, about 767 tokens per CV. That latency is five real model calls per
  CV, not the fake parser. What the run does not establish is how good a real model's report is: the prompts, the
  schemas, the fallback rules, the halt paths and the audit trail are covered by tests, but nobody has scored the
  reports themselves against a rubric. `python manage.py agents` prints the `[llm]` tag next to each agent, which is
  how you see the model answered.
- **Cost figures are estimates** (tokens from characters, a price constant in `evaluation/run_cost.py`).
- **Login throttling is in-process**: several workers each keep their own counters.
- **The access token lives in `localStorage`.** The browser keeps the bearer token there, so any script that gets into the
  page can read it. The UI escapes every server string it renders, which is what keeps that a theoretical risk here
  rather than an open hole. A deployment that needs more should move the token to `sessionStorage`, shorten
  `JWT_EXPIRE_MINUTES`, or put the API behind an `HttpOnly` cookie with a CSRF token.
- **Two endpoints are sized for a demo, not a queue.** `GET /hr/applications` takes `limit` but no `offset`, so there is
  no page two, and `GET /hr/jobs/{job_id}/ranking` rescores every application of that job on every request instead of
  reading the stored `Score` rows. With 75 CVs and one HR user both are fine; a real posting would need pagination and a
  cached score.
- The demo company and every CV are synthetic; do not add real personal data to `data/`.

## 16. Demo walkthrough

1. `python manage.py seed` then `python manage.py api`, open `http://localhost:8000/`.
2. Sign in as `candidate1` → **My applications** → apply to "Data Analyst" → upload a CV from `data/cvs/files/`
   (for example `cv_001.pdf`) → watch the status move to screened and shortlisted or hr_review.
3. Sign in as `hr` → **Dashboard** (funnel, volume, time to interview) → **Ranking** for that job → open a candidate:
   score breakdown, the evidence quote behind each point, the flags, then approve or reject with a reason.
4. **Interviews** → open a slot; back as the candidate, book it (the confirmation is printed to the terminal with
   `EMAIL_SENDER=console`).
5. As `candidate2`, try to open candidate1's application: it answers 404; as `hr`, open the **Audit log** and find the
   `access_denied` entry.
6. As `employee` → **HR policy Q&A**: ask "How many days of annual leave do I get?" (cites the leave policy, section 2),
   then "Do you offer a company car scheme?" (refuses and points to HR).
7. As `admin` → **System**: chunk counts, the latest evaluation runs, and the cost/latency card.
8. `python -m evaluation.run_policy --all-modes` and `python -m evaluation.run_ranking --split test` to reproduce the
   numbers in sections 4 and 5.

## 17. Roadmap status

`docs/ROADMAP.md` is the live list. One item is open: **D4**, a live Gmail send (`EMAIL_SENDER=gmail` + `GMAIL_USER` +
`GMAIL_APP_PASSWORD`, then book an interview and confirm the email arrives). **M7** is done: the six agents ran end to end
on the configured real provider (Groq) over 20 CVs on 2026-12-12, at a median of 10.6 s and a p95 of 15.0 s per CV.
Recent additions: the six-agent screening layer (`docs/MULTI_AGENT.md`, and
`docs/DEFENSE_MULTI_AGENT_AR.md` in Arabic for the discussion), the policy corpus and grounded policy assistant, the
scoring rubric v5 (test ranking 8/10, re-measured on config v5 on 2026-12-12), the security review, and
per-CV cost and latency in the evaluation page.
