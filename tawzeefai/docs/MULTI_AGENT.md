# The six agents, step by step

This is the long version of README section 5. It walks one candidate through the pipeline and names the file and the
function responsible for each line of the output.

## The shape of the system

```
run_application_pipeline(db, application_id)
└── _run(...)                       one transaction: commit at the end, rollback on any exception
    ├── _run_with_langgraph(...)    when langgraph is installed
    └── _run_sequential(...)        the same nodes as a plain loop otherwise
        └── Orchestrator           app/agents/orchestrator.py
            ├── load               read the application, the masked profile, the job
            ├── run_parser         ParserAgent      -> ParserOutput
            ├── run_screening      ScreeningAgent   -> ScreeningOutput   (+ halt?)
            ├── mark_screened      status parsed -> screened
            ├── run_ranking        rubric in code, then RankingAgent -> RankingOutput
            ├── run_bias           BiasAgent        -> BiasAuditOutput
            ├── run_policy         PolicyAgent      -> PolicyCheckOutput
            ├── decide             route + reasons
            └── finish             status + status_history + audit (one event per agent)
```

Every agent is an instance of `app/agents/base.py::Agent` and runs the same four steps:

1. **tools**: `evidence()` calls the tools it declares, which read the shared state and the database and never write;
2. **prompt**: `system_prompt()` is the agent's role and rules, `user_prompt()` adds the evidence it just collected;
3. **model**: `app/llm.py::complete_json(system, user, Schema)` returns one JSON object validated against the agent's
   Pydantic model, retrying once with the validation error;
4. **fallback**: if there is no model, or the answer does not validate, `fallback()` produces the same shape from a
   deterministic rule. The report records `used_llm: false` so the two cases are never confused.

## One candidate, end to end (CV 17, a strong data scientist)

**load.** The application must be `parsed`, its masked profile must exist, and the job must be in the database. The
orchestrator also reads the identity values of the *original* CV into memory (`identity_values`), only so the bias audit
can look for leaks. They are never written anywhere.

**Parser Agent.** Tools: `read_masked_profile`. Output:

```
summary: "9 skills, 2 roles (5.0 years), 1 education entries, 3 projects"
skills: [Statistics and Probability, Experiment Design, ..., NLP]   years_experience: 5.0   seniority: mid
```

**Screening Agent.** Tools: `read_profile_flags`, `scan_text_for_hidden_instructions`, `is_duplicate_cv`. Output:
`verdict: clean, signals: []`. The orchestrator then applies its own rule: `REVIEW_FLAGS & profile.flags` plus the
model's signals. Both empty, so the case continues.

**screened.** `parsed -> screened` through `can_transition`, with a note naming the agents that ran.

**Ranking Agent.** The orchestrator runs the rubric first (`Toolbox.score_with_rubric`, the same `score_candidate` as
before) and stores the `Score` row. The agent reads the result with `read_rubric_score`, the job with
`read_job_requirements` and the threshold with `shortlist_threshold`, then answers:

```
fit: strong   recommendation: shortlist   reasons: ["rubric total 92.5 against a shortlist threshold of 60.0"]
```

The number is the rubric's. The agent never produces a score of its own, so the ranking stays reproducible.

**Bias Auditor Agent.** Tools: `list_identity_fields` (names only), `find_identity_leaks` (names only),
`read_rubric_score`. Output: `risk: low, recommendation: proceed`. With no model it reports `medium` when the rubric
found no quotable evidence, and `high` only when an identity value is still readable in the masked text, which would be a
real bug.

**Policy Agent.** Tool: `search_policy`, which retrieves from `data/knowledge/policy` the passages about automated
screening, human review and discrimination. Output on the demo database: `checked: true`, sources
`10-data-protection-and-privacy.md - 2.4 Automated screening` and two more. It can only send a case to a human.

**decide.** The reasons list is built from: an empty profile, the score below the threshold, a ranking recommendation of
`hr_review`, a bias recommendation of `human_review`, and a policy problem that was actually checked. Empty list means
`shortlisted`, anything else means `hr_review`. There is no branch that produces `rejected`.

**finish.** One `can_transition` check, one `StatusHistory` row, one `application_screened` audit event with the route,
the score, the threshold, the reasons and a one-line summary of every agent, then one `agent_report` event per agent with
its full output. The identity values are scrubbed out of every string before it is written.

## The halt path (CV 73, a CV carrying a prompt injection)

```
load -> parser -> screening (verdict: suspicious, signals: [hidden_text, possible_injection])
              -> screened (parsed -> screened, note names the signals)
              -> hr_review
```

Ranking, Bias and Policy never run. There is no `Score` row for that application: the suspicious text was never read as
a job application, and nothing an injected instruction asked for was ever in front of an agent that could act on it.
`run_application_pipeline` returns `hr_review`, the audit event records `halted: true`, and HR sees the signal names.

The rule is enforced in `Orchestrator.run_screening` in code:

```python
signals = sorted(set(report.output.get("signals") or []) | (REVIEW_FLAGS & set(state["profile_flags"])))
```

A model may add a signal to that set. It cannot remove one, because the flags come from the database, not from the model.

## Why this is multi-agent and not a pipeline

A pipeline runs the same steps whatever each step said. Here the orchestrator's behaviour depends on the answers:

| What an agent says | What changes |
|---|---|
| Screening: `suspicious` | the path changes: three agents are skipped, and the case is not scored |
| Screening: an extra signal | the case is halted even though the code flags were empty |
| Ranking: `hr_review` above the threshold | the case goes to a human instead of the shortlist |
| Bias: `human_review` | the case goes to a human |
| Policy: `checked and not compliant` | the case goes to a human |
| Any agent: a bad or missing answer | that agent falls back to its rule, the others are unaffected |

Each agent also has its own tools and its own validated output, so an agent that has nothing to say cannot borrow
another agent's reasoning: the Ranking agent cannot read the identity fields, and the Bias auditor cannot change a score.

## Where the safety rules live

| Rule | Where | Test |
|---|---|---|
| never reject from the pipeline | `app/status.py` (only HR can move to `rejected`, and it needs a reason) | `tests/agents/test_pipeline.py::test_no_core_cv_is_ever_rejected_by_the_pipeline` |
| every transition through `can_transition` | `orchestrator._move` | `tests/agents/test_pipeline.py::test_the_pipeline_only_accepts_parsed_applications_and_runs_once` |
| a flagged CV is never shortlisted | `Orchestrator.run_screening` | `test_a_model_that_says_clean_cannot_clear_a_flagged_cv` |
| a flagged CV is never scored | the halt edge in `graph.py` | `test_a_halted_cv_never_reaches_the_reasoning_agents` |
| no personal data in the audit log | `identity_values` + `scrub` + `app/audit.py::redact` | `test_the_bias_auditor_reports_field_names_never_values` |
| one transaction per step | `graph._run` (commit once, rollback on any exception) | `test_a_failure_saves_nothing` |
| works without LangGraph | `_run_sequential` | `test_the_pipeline_still_works_without_langgraph` |
| works without a model | `Agent.run` fallback | `test_every_agent_returns_its_own_validated_output` |

## Trying it

```bash
python manage.py agents          # CV 17, CV 9 and CV 73, no key needed, prints every report
python manage.py agents 17       # one CV
python manage.py test            # the whole suite
```

With a key in `.env` (`LLM_PROVIDERS=groq,gemini` or `LLM_PROVIDER=openai`), the same command calls the real model for
each agent and the `[llm]` tag appears next to each name. The prompts and the outputs stay the same shape, which is the
point of validating them.
