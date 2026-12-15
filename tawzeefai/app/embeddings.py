"""Embeddings in one place. FAKE_EMBEDDINGS=true (default) = hashed bag-of-words vectors: fast, deterministic,
no download (tests/CI). For real runs set FAKE_EMBEDDINGS=false and `pip install sentence-transformers`."""
import hashlib
import math
import re

from app.config import settings

_model = None


def _fake(text: str, dim: int) -> list[float]:
    vec = [0.0] * dim
    for tok in re.findall(r"\w+", text.lower()):
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0
        vec[(h >> 24) % dim] += 0.5
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed(texts: list[str]) -> list[list[float]]:
    if settings.fake_embeddings:
        return [_fake(t, settings.embedding_dim) for t in texts]
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(settings.embedding_model)
    return _model.encode(texts, normalize_embeddings=True).tolist()


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)) or 1.0, math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)
