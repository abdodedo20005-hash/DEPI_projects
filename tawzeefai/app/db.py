"""Engine, session and database initialisation (tables + PostgreSQL extras)."""
from sqlalchemy import DateTime, Uuid, create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.models import Base

_url = settings.database_url
if _url.startswith("sqlite"):
    _kwargs = {"connect_args": {"check_same_thread": False}}
    if _url in ("sqlite://", "sqlite:///:memory:"):
        _kwargs["poolclass"] = StaticPool
else:
    _kwargs = {"pool_pre_ping": True}

engine = create_engine(_url, **_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


POSTGRES_EXTRAS = [
    # full-text search column for the BM25-style half of hybrid retrieval ('simple' works for Arabic + English)
    "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector "
    "GENERATED ALWAYS AS (to_tsvector('simple', coalesce(content, ''))) STORED",
    "CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv)",
    "CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)",
    # audit log is append-only even for raw SQL
    """CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
       BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS audit_log_no_mutation ON audit_log",
    "CREATE TRIGGER audit_log_no_mutation BEFORE UPDATE OR DELETE ON audit_log "
    "FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()",
    "DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log",
    "CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable()",
]


def init_db(eng=None) -> None:
    eng = eng or engine
    if settings.use_supabase:
        # Hosted schema changes are owned by Supabase migrations. Fail fast on an uninitialized database.
        with eng.connect() as conn:
            conn.execute(text("SELECT auth_uid, role_id FROM public.users LIMIT 0"))
            conn.execute(text("SELECT storage_path FROM public.cvs LIMIT 0"))
        return
    if eng.dialect.name == "postgresql":
        with eng.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    with eng.begin() as conn:
        if eng.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(4261208001)"))
        else:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(conn)
        # Existing standalone development databases predate the Supabase model columns.
        columns = {column["name"] for column in inspect(conn).get_columns("users")}
        if "auth_uid" not in columns:
            uuid_type = Uuid().compile(dialect=conn.dialect)
            conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN auth_uid {uuid_type}")
            conn.exec_driver_sql("CREATE UNIQUE INDEX local_users_auth_uid ON users (auth_uid)")
        if "role_id" not in columns:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN role_id SMALLINT REFERENCES roles (id)")
        if "updated_at" not in columns:
            timestamp_type = DateTime(timezone=True).compile(dialect=conn.dialect)
            conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN updated_at {timestamp_type}")
            conn.exec_driver_sql("UPDATE users SET updated_at = created_at")
    if eng.dialect.name == "postgresql":
        with eng.begin() as conn:
            for stmt in POSTGRES_EXTRAS:
                conn.execute(text(stmt))
