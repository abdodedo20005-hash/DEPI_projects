# Policy Q&A: what changed and why

The assistant refused questions whose answer is in the handbook. The measured record is in `README.md` (section 4); this
note is the short version of the engineering.

## The three causes

1. **The gates only saw the question's literal words.** "when do I get paid" against a corpus that says "pay cycle" was
   read as off-topic. Fixed with a phrase map and an expanded Arabic-to-English lexicon (`app/rag/text.py`).
2. **The LLM rewrite outvoted the question.** With a real key, the model's paraphrase was weighted the same as the words
   the employee typed, so "payday" became "final settlement, payslip, exit" and dragged the resignation document up.
   Fixed by ranking on the question's own words (idf-weighted) and demoting the rewrite to a recall term
   (`app/rag/retrieve.py`).
3. **A model "not found" could cancel a full-coverage hit.** Fixed in `app/rag/answer.py`: when the gates pass and the
   best hit covers the question, the deterministic extraction is returned instead.

## The ranking, in one paragraph

Each of the twelve documents is scored from its own title and heading lines against the question's own words, and that
score is added to every chunk in the document, so the document is chosen before its sections are ordered. Inside the
document, the heading match outweighs the body match. Below `DOC_MIN` the document score is too weak to steer and the
ranking falls back to global, so a question that spans documents is not forced into one. The weights are named constants
at the top of `app/rag/retrieve.py`.

## The guard that keeps it fixed

`tests/rag/test_lexicon_targets.py` fails if any lexicon entry, English alias or phrase replacement points at a target
where no policy chunk contains any of its words and the target is not in `UNKNOWN_TOPIC_WORDS`. A synonym pointing at a
word the corpus never uses is not a harmless no-op: the gate reads the question's rarest word as unknown and refuses, which
is how "هاخد شهادة خبرة؟" was refused while section 5. References answers it.

## The evaluation

`evaluation/data/policy_paraphrases.json` (88 questions, 74 answerable across the twelve documents in Arabic and English,
14 unanswerable) and `evaluation/run_policy_paraphrases.py`, exposed as `python manage.py eval-policy`. Current score
87/88 with all 14 unanswerable questions refused; the one failure is documented in the README.
