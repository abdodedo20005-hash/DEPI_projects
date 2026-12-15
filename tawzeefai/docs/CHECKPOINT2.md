# Checkpoint 2: the four modules (Nov 8 to Nov 18)

> Historical. This describes how the four modules were split in November 2026. Every spec it mentions now passes, no
> `NOT_YET` marker is left, and the branches below are merged; the file is kept as the record of that checkpoint.

How everyone works
1. `git checkout -b feature/<module>` and work ONLY inside your package.
2. Your target is an executable spec in `tests/<module>/`. It is marked `xfail(strict=True)` today. Implement your
   function, run the spec, and when it passes DELETE the `NOT_YET` marker line (CI fails on a strict XPASS to remind you).
3. Open a Pull Request with the template. Paste measured numbers (not "works").
4. Never change `app/contracts.py` or `app/models.py` in a feature PR.
5. Until the LLM provider is decided, develop with `LLM_PROVIDER=fake` (`FakeLLM.register(...)` for canned answers).

| Owner | Branch | You implement | Spec to satisfy | Evaluation script |
|---|---|---|---|---|
| A | `feature/ingest` | `app/ingest/validate.py`, `parse.py`, `mask.py` + upload endpoint (`POST /applications/{id}/cv`) | `tests/ingest/` | parser precision/recall vs `ground_truth` in `data/cvs/meta` |
| B | `feature/scoring` | `app/scoring/score.py` (+ review `ranking_cases.DRAFT.json` alone, then rename it) | `tests/scoring/` | `python -m evaluation.run_ranking`, `run_bias` |
| C | `feature/rag` | `app/rag/index.py`, `retrieve.py`, `answer.py`; expand `data/handbook/handbook.md`, rebuild PDF + `qa.json` | `tests/rag/` | `python -m evaluation.run_rag` (4-setting table) |
| D | `feature/scheduling` | `app/scheduling/slots.py` (atomic booking), email sender interface, status endpoints | `tests/scheduling/` | double-booking test, email-failure test |

Order of dependencies: A, B, C and D are independent (B's spec uses hand-built CVs). The orchestrator (Checkpoint 3)
needs A + B + D merged.

Done for the checkpoint = all four specs pass without xfail, CI green, and the numbers are in the PR descriptions.
