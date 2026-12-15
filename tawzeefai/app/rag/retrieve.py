"""Hybrid retrieval over the `chunks` table: metadata filter + vector search + BM25 keyword search, merged with RRF, then re-ranked.

Modes (they exist so the evaluation can show what each ingredient adds):
  vector                 cosine similarity only, searching ALL collections
  hybrid                 vector + BM25 merged with Reciprocal Rank Fusion, ALL collections
  hybrid_filter          the same, restricted by metadata (doc_type / job_id)
  hybrid_filter_rerank   + a lightweight re-ranker (query-term coverage and section-title match)   <- production default
Vector search is plain cosine in Python (a few hundred chunks); the embeddings live in a pgvector column on PostgreSQL.
"""
import logging
import math
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.embeddings import embed
from app.llm import LLMError, get_llm
from app.models import Chunk
from app.rag.text import analyze_query, is_arabic, stems

log = logging.getLogger("tawzeef.rag")
MODES = ("vector", "hybrid", "hybrid_filter", "hybrid_filter_rerank")
RRF_K = 60
# re-ranker weights: the question's own words outrank the model's rewrite, and a heading match counts for more than body
W_FLAT = 0.02     # plain share of the question's words in the chunk: keeps short questions from over-weighting one word
W_OWN = 0.25      # idf-weighted share of the question's own words in the chunk
W_REWRITE = 0.02  # the same for the LLM rewrite: recall only
W_TITLE = 0.30    # idf-weighted share of the question's own words in the section heading
W_DOC = 0.12      # how strongly this chunk's document carries the question's own words
DOC_MIN = 0.34    # below this the document score is too weak to steer: rank globally instead
_REWRITES: dict[str, str] = {}


@dataclass
class Hit:
    chunk: Chunk
    score: float
    vector: float = 0.0
    bm25: float = 0.0
    coverage: float = 0.0
    intent: float = 0.0
    stems: set[str] = field(default_factory=set)


def _real_llm_configured() -> bool:
    return bool(settings.llm_providers) or settings.llm_provider != "fake"


def rewrite_query(question: str) -> str:
    """English search keywords for the question's meaning, from the LLM (only when a real LLM is configured).

    Every question goes through this, not only Arabic ones: an employee types "how many days off do I get", and the
    corpus says "annual leave entitlement". The rewrite supplies the words the policy uses, so retrieval and the
    answerability gate work on the meaning rather than the exact wording. Cached per question, and empty without a model.
    """
    if not _real_llm_configured():
        return ""
    if question not in _REWRITES:
        try:
            _REWRITES[question] = get_llm().complete_text(
                "Rewrite the HR question as short English search keywords and synonyms, the words a company policy "
                "would use, max 12 words. No punctuation, no explanation, keywords only.",
                question, max_tokens=60).strip()
        except LLMError as exc:
            log.warning("query rewrite skipped: %s", str(exc)[:100])
            _REWRITES[question] = ""
    return _REWRITES[question]


def expand_question(question: str) -> tuple[str, list[set[str]]]:
    """(text to search with, question groups), both including the rewrite when a model supplies one.

    Retrieval and the answerability gate must see the same groups, otherwise a hit's coverage is measured against one
    set of words and judged against another.
    """
    expanded, groups = analyze_query(question)
    extra = rewrite_query(question)
    if extra:
        expanded = f"{expanded} {extra}"
        groups = groups + [{s} for s in stems(extra, ascii_only=True)]
    return expanded, groups


def _weighted_share(groups: list[set[str]], present: set[str], idf_of) -> float:
    """Share of the question found in a chunk, weighting each word group by how rare it is.

    A rare word carries the subject ("harassment", "payday", "grievance"); a common one ("get", "days", "how") carries
    almost nothing. Flat coverage counts them the same, which is how the wrong document used to win when several
    documents shared the common words.
    """
    if not groups:
        return 0.0
    weights = [max((idf_of(s) for s in g), default=0.0) for g in groups]
    total = sum(weights)
    if total <= 0:
        return 0.0
    return sum(w for g, w in zip(groups, weights) if g & present) / total


def _document_scores(chunks: list, own_groups: list[set[str]], idf_of) -> dict[str, float]:
    """Score each document from its title and heading lines, against the question's own words.

    A document is chosen before any section inside it is ranked: "annual bonus" belongs to the document whose headings
    are about pay and bonus, not to the one whose only heading on the subject is "Bonus on leaving". Headings are the
    document's own statement of what it covers, so they carry more per word than body text.
    """
    profiles: dict[str, set[str]] = {}
    for c in chunks:
        profile = profiles.setdefault(c.doc_name, set())
        profile |= set(stems(f"{c.doc_name} {c.section or ''}", ascii_only=True))
    return {doc: _weighted_share(own_groups, profile, idf_of) for doc, profile in profiles.items()}


def _cosine(a, b) -> float:
    a, b = list(map(float, a)), list(map(float, b))
    na, nb = math.sqrt(sum(x * x for x in a)) or 1.0, math.sqrt(sum(y * y for y in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def _chunk_stems(c: Chunk) -> list[str]:
    return stems(f"{c.section or ''} {c.content}", ascii_only=True)


def _bm25(query: list[str], docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    n = len(docs) or 1
    avg = (sum(len(d) for d in docs) / n) or 1.0
    df: dict[str, int] = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    scores = []
    for d in docs:
        tf: dict[str, int] = {}
        for t in d:
            tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for t in query:
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        scores.append(s)
    return scores


def candidate_chunks(db: Session, doc_types: set[str] | None, job_id: str | None) -> list[Chunk]:
    q = select(Chunk)
    if doc_types:
        q = q.where(Chunk.doc_type.in_(sorted(doc_types)))
    if job_id:
        q = q.where(Chunk.job_id == job_id)
    return list(db.scalars(q.order_by(Chunk.id)).all())


def retrieve(db: Session, query: str, *, doc_types: set[str] | None = None, job_id: str | None = None,
             mode: str = "hybrid_filter_rerank", k: int = 5) -> list[Hit]:
    if mode not in MODES:
        raise ValueError(f"unknown retrieval mode '{mode}' (use one of {MODES})")
    filtered = mode in ("hybrid_filter", "hybrid_filter_rerank")
    chunks = candidate_chunks(db, doc_types if filtered else None, job_id if filtered else None)
    if not chunks:
        return []
    expanded, groups = expand_question(query)
    # the question's own words decide the ranking; the rewrite only adds recall, so a model that paraphrases into the
    # wrong document cannot drag the answer there
    own_groups = analyze_query(query)[1]
    extra = rewrite_query(query)
    rewrite_groups = [{s} for s in stems(extra, ascii_only=True)] if extra else []
    q_stems = list(dict.fromkeys(s for g in groups for s in sorted(g)))
    q_vec = embed([expanded])[0]
    chunk_stems = [_chunk_stems(c) for c in chunks]
    df: dict[str, int] = {}
    for cs in chunk_stems:
        for term in set(cs):
            df[term] = df.get(term, 0) + 1

    def idf_of(term: str) -> float:
        return math.log(1 + n / (1 + df.get(term, 0)))
    vec = [_cosine(q_vec, c.embedding) if c.embedding is not None else 0.0 for c in chunks]
    bm = _bm25(q_stems, chunk_stems)
    n = len(chunks)
    vec_rank = sorted(range(n), key=lambda i: (-vec[i], i))
    bm_rank = sorted((i for i in range(n) if bm[i] > 0), key=lambda i: (-bm[i], i))
    rrf = [0.0] * n
    for rank, i in enumerate(vec_rank[:30]):
        rrf[i] += 1 / (RRF_K + rank + 1)
    for rank, i in enumerate(bm_rank[:30]):
        rrf[i] += 1 / (RRF_K + rank + 1)
    doc_scores = _document_scores(chunks, own_groups, idf_of) if mode == "hybrid_filter_rerank" else {}
    if doc_scores and max(doc_scores.values()) < DOC_MIN:
        doc_scores = {}  # no document clearly owns the question: rank globally, do not force one
    hits = []
    for i, c in enumerate(chunks):
        s = set(chunk_stems[i])
        section_stems = set(stems(c.section or "", ascii_only=True))
        coverage = (sum(1 for g in groups if g & s) / len(groups)) if groups else 0.0
        own_coverage = _weighted_share(own_groups, s, idf_of)
        rewrite_coverage = _weighted_share(rewrite_groups, s, idf_of)
        title = _weighted_share(own_groups, section_stems, idf_of)
        if mode == "vector":
            score = vec[i]
        elif mode == "hybrid_filter_rerank":
            score = (rrf[i] + W_FLAT * coverage + W_OWN * own_coverage + W_REWRITE * rewrite_coverage
                     + W_TITLE * title + W_DOC * doc_scores.get(c.doc_name, 0.0))
        else:
            score = rrf[i]
        hits.append(Hit(c, score, vec[i], bm[i], coverage, own_coverage, s))
    hits.sort(key=lambda h: (-h.score, h.chunk.id))
    return hits[:k]
