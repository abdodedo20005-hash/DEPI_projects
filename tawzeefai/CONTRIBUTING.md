# Working agreement

> Historical. The module branches below were merged into `main` in December 2026; the agreement is kept as the record of
> how the team worked.

1. One branch per module: `feature/ingest`, `feature/scoring`, `feature/rag`, `feature/scheduling`. `main` is protected.
2. Open a PR using the template; paste the measured done-criteria (numbers, not "works").
3. A PR is merged only when CI is green and the foundation owner approved it.
4. Never edit `app/contracts.py` or `app/models.py` inside a feature PR. Need a change? Open a separate small PR and explain why.
5. Never commit secrets (`.env`), real CVs or real personal data. All sample data is synthetic.
6. Dev/test split: tune thresholds on `dev`, report results on `test` only.
7. Code, comments, docstrings and print messages are in English.
