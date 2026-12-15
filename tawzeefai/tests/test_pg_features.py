"""PostgreSQL-only features: pgvector similarity + full-text column (C's RAG relies on these)."""
from sqlalchemy import text

from app.embeddings import embed
from app.models import Chunk
from tests.conftest import needs_postgres


@needs_postgres
def test_vector_search_and_fulltext(db):
    docs = ["annual leave is 21 working days", "overtime is paid at 1.5 times", "passwords change every 90 days"]
    for i, (d, v) in enumerate(zip(docs, embed(docs))):
        db.add(Chunk(doc_type="handbook", doc_name="hr_handbook.pdf", page=i + 1, section="x", content=d, embedding=v))
    db.commit()
    q = embed(["how many leave days"])[0]
    row = db.execute(text("SELECT content FROM chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT 1"),
                     {"q": str(q)}).scalar()
    assert "leave" in row
    fts = db.execute(text("SELECT content FROM chunks WHERE tsv @@ plainto_tsquery('simple', 'overtime')")).scalars().all()
    assert len(fts) == 1 and "overtime" in fts[0]
