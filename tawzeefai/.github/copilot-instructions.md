Read `AGENTS.md` first: it holds the full project rules. Summary of the non-negotiables:
- Speak Arabic to the user; write all code, comments, commit messages in English.
- Start every session with `python manage.py status`, then read `docs/PROJECT_STATE.md` and `docs/ROADMAP.md`.
- Never read or print `.env` or any API key. Never push, never touch `main`. Do not edit `app/contracts.py` or `app/models.py` without explicit approval.
- Work only in the module that matches the current branch; run `python manage.py test` after every step; never weaken tests.
- Stop and ask the user when a decision, key, or Docker/Postgres is needed, when a test fails twice, or after 3 completed tasks.
