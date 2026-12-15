"""Module C, answering: ground every answer in retrieved chunks, cite document + page, and say "not found" instead of guessing.

Contract: app.contracts.answer_policy(question, job_id=None) -> PolicyAnswer
  * job_id is None  -> HR handbook question (employees);
  * job_id given    -> a question about that one job description (candidates).
A deterministic answerability gate decides found / not found BEFORE any LLM is involved: the LLM can only say "not found" too,
it can never turn a not-found into a found. Without a real LLM the answer is the best matching sentence(s) of the handbook.
"""
import re
from dataclasses import replace

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.contracts import PolicyAnswer, Source
from app.db import SessionLocal
from app.llm import LLMError, get_llm
from app.models import Job
from app.rag.index import SENTENCE_SPLIT
from app.rag.retrieve import Hit, _chunk_stems, _real_llm_configured, candidate_chunks, expand_question, retrieve
from app.rag.text import analyze_query, is_arabic, stems, wants_number

POLICY_DOC_TYPES = {"policy"}
MISSING_MAX = 0.34  # more than this share of the question's words unknown to the whole collection -> not found
COVERAGE_MIN = 0.5  # the best chunks must contain at least this share of the question's words
JOB_COVERAGE_MIN = 0.2
NOT_FOUND = {"en": "I could not find this in the HR handbook. Please contact HR.",
             "ar": "مش لاقي الإجابة دي في دليل الموظف. من فضلك كلّم قسم الموارد البشرية (HR)."}
JOB_NOT_FOUND = {"en": "I could not find this in the job descriptions.", "ar": "مش لاقي الإجابة دي في أوصاف الوظائف."}


class GroundedAnswer(BaseModel):
    found: bool
    answer: str = ""


def collection_stems(db: Session, doc_types: set[str] | None, job_id: str | None) -> set[str]:
    return {s for c in candidate_chunks(db, doc_types, job_id) for s in _chunk_stems(c)}


def collection_df(db: Session, doc_types: set[str] | None, job_id: str | None) -> dict[str, int]:
    """How many chunks mention each stem: used to spot a question about something the policy never mentions at all."""
    df: dict[str, int] = {}
    for chunk in candidate_chunks(db, doc_types, job_id):
        for stem in set(_chunk_stems(chunk)):
            df[stem] = df.get(stem, 0) + 1
    return df


def asks_about_an_unknown_topic(groups: list[set[str]], known_df: dict[str, int] | None) -> bool:
    """True when the question's most specific term appears in no chunk at all ("office dogs", "company car scheme").

    The rarest term carries the topic, so if nothing in the collection mentions it, the policy does not cover it and the
    answer must be a clean refusal rather than the nearest paragraph that happens to share generic words.
    """
    if not groups or not known_df:
        return False

    def group_df(group: set[str]) -> int:
        # a group is known when ANY of its variants appears (aliases add variants), so take the maximum
        return max((known_df.get(stem, 0) for stem in group), default=0)

    return group_df(min(groups, key=group_df)) == 0


def is_answerable(groups: list[set[str]], hits: list[Hit], known: set[str], *, coverage_min: float = COVERAGE_MIN) -> bool:
    if not hits or not groups:
        return False
    missing = [g for g in groups if not (g & known)]
    if len(missing) / len(groups) > MISSING_MAX:
        return False
    return max(h.coverage for h in hits[:3]) >= coverage_min


def _best_sentences(groups: list[set[str]], hits: list[Hit], limit: int = 2, numeric: bool = False) -> list[tuple[str, Hit]]:
    """Pick the 1-2 sentences of the top chunks that match the question best.

    score = question words in the sentence + half a point per question word found in the chunk's section title,
    + a bonus for digits when the question asks "how many / when"; ties favour higher-ranked chunks."""
    scored = []
    for rank, h in enumerate(hits[:3]):
        section_stems = set(stems(h.chunk.section or "", ascii_only=True))
        for sentence in SENTENCE_SPLIT.split(h.chunk.content):
            s_stems = set(stems(sentence, ascii_only=True))
            in_sentence = sum(1 for g in groups if g & s_stems)
            in_section = sum(1 for g in groups if g & section_stems and not g & s_stems)
            bonus = 0.5 if numeric and re.search(r"\d", sentence) else 0.0
            # a sentence from a better-matching chunk wins over a sentence from a weaker one: the retrieval score is
            # evidence about the whole chunk, not only about this one sentence
            chunk_weight = 1.5 * h.coverage + 0.3 * (3 - rank)
            scored.append((in_sentence + 0.5 * in_section + bonus + chunk_weight, sentence.strip(), h, s_stems))
    scored.sort(key=lambda t: -t[0])
    chosen, covered = [], set()
    for score, sentence, hit, s_stems in scored:
        new = {i for i, g in enumerate(groups) if g & s_stems} - covered
        if score >= 0.5 and (not chosen or new) and all(sentence != c[0] for c in chosen):
            chosen.append((sentence, hit))
            covered |= new
        if len(chosen) == limit:
            break
    return chosen


def render_tables(text: str) -> str:
    """Turn a markdown table inside an answer into readable lines: "Service 1 to 5 years: 24 working days"."""
    lines = text.splitlines()
    if not any(line.strip().startswith("|") for line in lines):
        return text
    out, block = [], []
    def flush() -> None:
        if not block:
            return
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in block
                if not set(line.strip()) <= set("|-: ")]
        if len(rows) >= 2:
            header, body = rows[0], rows[1:]
            for row in body:
                label = row[0] if row else ""
                parts = [f"{header[i]}: {row[i]}" for i in range(1, min(len(header), len(row))) if row[i]]
                out.append(f"{label}: " + "; ".join(parts) + "." if parts else f"{label}.")
        else:
            out.extend(" ".join(row) for row in rows)
        block.clear()
    for line in lines:
        if line.strip().startswith("|"):
            block.append(line)
        else:
            flush()
            out.append(line)
    flush()
    return " ".join(part.strip() for part in out if part.strip())


def _sources(chosen: list[tuple[str, Hit]]) -> list[Source]:
    seen, out = set(), []
    for _, h in chosen:
        key = (h.chunk.doc_name, h.chunk.page, h.chunk.section)
        if key not in seen:
            seen.add(key)
            out.append(Source(doc=h.chunk.doc_name, page=h.chunk.page, section=h.chunk.section))
    return out


def _llm_answer(question: str, hits: list[Hit]) -> GroundedAnswer | None:
    context = "\n".join(f"[{i + 1}] ({h.chunk.section}, page {h.chunk.page}) {h.chunk.content}" for i, h in enumerate(hits[:4]))
    system = ("You answer HR questions using ONLY the numbered context. Answer in the language of the question, briefly. "
              "When the context gives the answer as a table or in tiers, answer with the relevant rows or tiers instead of "
              "returning found=false: leave entitlement by years of service is an answer even when the question does not say "
              "how many years the employee has, and a table of limits is an answer for \"what is the limit\". Return "
              "found=false only when the context does not cover the question's topic at all. Keep numbers and units exactly as "
              "the context writes them: write \"24 working days\", not \"24 days\", and keep the label of the row or tier "
              "you took the number from. Never use outside knowledge.")
    try:
        return get_llm().complete_json(system, f"Context:\n{context}\n\nQuestion: {question}", GroundedAnswer, max_tokens=300)
    except LLMError:
        return None


def coverage_of(groups: list[set[str]], hit: Hit) -> float:
    """Share of the question's own words that this chunk contains, measured the way retrieval measures it."""
    return (sum(1 for g in groups if g & hit.stems) / len(groups)) if groups else 0.0


def with_own_coverage(hits: list[Hit], groups: list[set[str]]) -> list[Hit]:
    """The same hits with coverage recomputed against the question's own words.

    Retrieval searched with the rewrite included, so its coverage is measured against the expanded word set. The gate
    has to judge the question as asked, otherwise a synonym the model added dilutes the score and a covered question is
    refused for having more words.
    """
    return [replace(hit, coverage=coverage_of(groups, hit)) for hit in hits]


def fully_covered(hits: list[Hit]) -> bool:
    """True when one of the top chunks contains every term of the question (coverage 1.0).

    That is the case where the corpus demonstrably covers the question, so a model answering "not found" is contradicting
    the retrieval rather than the policy: the deterministic extraction is the answer, and refusing would be the bug.
    """
    return bool(hits) and max(h.coverage for h in hits[:3]) >= 1.0


def answer_from_hits(question: str, hits: list[Hit], known: set[str], *, coverage_min: float = COVERAGE_MIN,
                     not_found: dict | None = None, use_llm: bool = True,
                     known_df: dict[str, int] | None = None) -> PolicyAnswer:
    lang = "ar" if is_arabic(question) else "en"
    _, own_words = analyze_query(question)
    _, groups = expand_question(question)  # the same words retrieval searched with, rewrite included
    # The gate reads the question's OWN words: a synonym the model added must not make a topic the corpus never mentions
    # look covered ("company car" rewritten to "vehicle allowance" still has to be refused), and must not dilute the
    # coverage of a question the corpus does cover.
    if asks_about_an_unknown_topic(own_words, known_df):
        return PolicyAnswer(answer=(not_found or NOT_FOUND)[lang], sources=[], found=False)
    hits = with_own_coverage(hits, own_words)
    if not is_answerable(own_words, hits, known, coverage_min=coverage_min):
        return PolicyAnswer(answer=(not_found or NOT_FOUND)[lang], sources=[], found=False)
    chosen = _best_sentences(groups, hits, numeric=wants_number(question))
    if not chosen:
        return PolicyAnswer(answer=(not_found or NOT_FOUND)[lang], sources=[], found=False)
    text = render_tables(" ".join(s for s, _ in chosen))
    if use_llm and _real_llm_configured():
        generated = _llm_answer(question, hits)
        if generated is not None:
            if generated.found:
                text = generated.answer or text
            elif not fully_covered(hits):
                # the model and the gate agree that the context does not answer this
                return PolicyAnswer(answer=(not_found or NOT_FOUND)[lang], sources=[], found=False)
            # otherwise the top chunk holds every question term: keep the deterministic extraction instead of a refusal
    return PolicyAnswer(answer=text, sources=_sources(chosen), found=True)


def answer_policy(question: str, job_id: str | None = None) -> PolicyAnswer:
    # employees ask against the policy corpus (data/knowledge/policy); the older handbook PDF stays indexed for its own
    # evaluation set but is no longer the production source
    doc_types = {"job_description"} if job_id else POLICY_DOC_TYPES
    with SessionLocal() as db:
        hits = retrieve(db, question, doc_types=doc_types, job_id=job_id, k=5)
        known = collection_stems(db, doc_types, job_id)
        known_df = collection_df(db, doc_types, job_id)
    return answer_from_hits(question, hits, known, coverage_min=JOB_COVERAGE_MIN if job_id else COVERAGE_MIN,
                            not_found=JOB_NOT_FOUND if job_id else None, known_df=known_df)


def answer_handbook(question: str) -> PolicyAnswer:
    """The legacy handbook set (evaluation/data/qa.json) measured against the PDF handbook only.

    Production employee questions go to answer_policy(), which reads the policy corpus; this keeps the old evaluation
    honest about what it measures instead of letting the two corpora mix.
    """
    with SessionLocal() as db:
        hits = retrieve(db, question, doc_types={"handbook"}, k=5)
        known = collection_stems(db, {"handbook"}, None)
    return answer_from_hits(question, hits, known)


def rank_jobs(db: Session, question: str, k: int = 3, mode: str = "hybrid_filter_rerank") -> list[tuple[str, float]]:
    """Which job descriptions match the question best? Sum of each job's two best chunk scores."""
    hits = retrieve(db, question, doc_types={"job_description"}, mode=mode, k=60)
    per_job: dict[str, list[float]] = {}
    for h in hits:
        if h.chunk.job_id:
            per_job.setdefault(h.chunk.job_id, []).append(h.score)
    ranked = sorted(((j, sum(sorted(s, reverse=True)[:2])) for j, s in per_job.items()), key=lambda t: (-t[1], t[0]))
    return ranked[:k]


def answer_job_question(question: str) -> PolicyAnswer:
    """A candidate asks about jobs without naming one ("which role needs OpenCV?"): answer with the best matching job.

    The best-retrieval job is only a first guess: if the answer is not grounded in it, the next ranked job is tried
    before the question is refused, so a term that lives in one job description is still found.
    """
    with SessionLocal() as db:
        ranked = rank_jobs(db, question, k=6)
        if not ranked:
            return PolicyAnswer(answer=JOB_NOT_FOUND["ar" if is_arabic(question) else "en"], sources=[], found=False)
        for best, _score in ranked:
            title = db.get(Job, best).title
            hits = retrieve(db, question, doc_types={"job_description"}, job_id=best, k=3)
            known = collection_stems(db, {"job_description"}, best)
            answer = answer_from_hits(question, hits, known, coverage_min=JOB_COVERAGE_MIN,
                                      not_found=JOB_NOT_FOUND, use_llm=False)
            if not answer.found:
                continue
            others = ", ".join(j for j, _ in ranked if j != best)
            prefix = f"Best match: {title} ({best})." + (f" Also consider: {others}." if others else "")
            return PolicyAnswer(answer=f"{prefix} {answer.answer}", sources=answer.sources, found=True)
        return PolicyAnswer(answer=JOB_NOT_FOUND["ar" if is_arabic(question) else "en"], sources=[], found=False)
