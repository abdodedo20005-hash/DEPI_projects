# Team decisions (one line each; change only by agreement + a PR)

| Topic | Decision |
|---|---|
| Backend / DB / UI | FastAPI, PostgreSQL + pgvector, plain HTML/CSS/JS served by the API (Streamlit removed in 0.2.0) |
| Orchestration | LangGraph (Checkpoint 3), Postgres checkpointer |
| Embeddings | BAAI/bge-m3 (1024 dims) for real runs; `FAKE_EMBEDDINGS=true` in tests/CI |
| LLM provider and model | PROPOSED (confirm): FREE only. `LLM_PROVIDERS=groq,gemini`: Groq `openai/gpt-oss-120b` (or `qwen/qwen3.8-27b`) first, then Google `gemini-3.8-flash`; automatic fail-over, `LLM_CACHE_DIR` keeps progress across daily quotas; `fake` for everyday development and CI. Synthetic data only (the free tiers of some providers may train on prompts). A paid provider stays optional |
| Jobs | 18 in the catalog: 6 `core` (CVs + ranking cases), 12 `catalog` (retrieval / job-QA only) |
| Scoring | weights 45/25/10/15/5 with `project_credit` 0.75, `title_word_matching` and `missing_must_have_cap` 55 (config v5), evidence-aware skill credit, shortlist threshold 60 tuned on DEV only |
| Ranking case passes | top-1 correct AND Spearman >= 0.8 (see `evaluation/metrics.py`); target 8 of 10 TEST cases |
| Data splits | tune on `dev`, report on `test`; never mix |
| Rejection | never automatic: HR/admin decision + written reason (`app/status.py`) |
| Git | branch per module, Pull Request into `main`, CI must be green, contracts/models change only in their own PR |
| Language | code, comments, docstrings, messages in English |
