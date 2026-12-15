---
description: Continue the roadmap step by step (max 3 tasks), testing after each step
mode: agent
agent: agent
---
Continue the project following AGENTS.md exactly.
1. Run `python manage.py status` and read docs/PROJECT_STATE.md and docs/ROADMAP.md.
2. Choose the first unchecked task for the module of my current branch (if the branch is not a module branch, ask me which module).
3. Implement it in small steps. After each step run `python manage.py test` and fix failures; never weaken tests.
4. When a task is done: tick its checkbox in docs/ROADMAP.md, add one dated line to the log in docs/PROJECT_STATE.md, and make a local
   commit on this branch (never push).
5. Repeat for at most 3 tasks, or stop earlier on any "stop and ask" condition from AGENTS.md.
6. Finish with a short Arabic summary: what you did, test results, what is next, and anything I must do (keys, decisions, PR).
