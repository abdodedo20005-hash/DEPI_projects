---
description: Check my branch and prepare the Pull Request text
mode: agent
agent: agent
---
Do not push. Run `python manage.py test` and `python manage.py data`. Inspect `git diff main...HEAD` for secrets, real personal data,
changes to app/contracts.py or app/models.py, weakened tests, and files outside this branch's module. Then give me, in Arabic, the result
of each check, and write the PR description in English using .github/pull_request_template.md (include measured numbers, not "works").
