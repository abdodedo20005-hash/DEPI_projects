-- Initial TawzeefAI schema transcribed from the existing SQLAlchemy models.
-- Plain CREATE statements make this migration fail if an application table already exists.
create extension if not exists vector with schema extensions;
set local search_path = public, extensions;

CREATE TABLE users (
    id SERIAL NOT NULL,
    email VARCHAR(255) NOT NULL,
    hashed_password VARCHAR(255) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE jobs (
    job_id VARCHAR(64) NOT NULL,
    title VARCHAR(255) NOT NULL,
    title_ar VARCHAR(255) NOT NULL,
    tier VARCHAR(16) NOT NULL,
    version INTEGER NOT NULL,
    spec JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (job_id)
);

CREATE TABLE audit_log (
    id SERIAL NOT NULL,
    actor_id INTEGER,
    actor_role VARCHAR(20) NOT NULL,
    action VARCHAR(64) NOT NULL,
    entity VARCHAR(64) NOT NULL,
    entity_id VARCHAR(64),
    details JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX ix_audit_log_action ON audit_log (action);

CREATE INDEX ix_audit_log_created_at ON audit_log (created_at);

CREATE TABLE applications (
    id SERIAL NOT NULL,
    candidate_id INTEGER NOT NULL,
    job_id VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    cv_filename VARCHAR(255),
    cv_sha256 VARCHAR(64),
    cv_path VARCHAR(500),
    hr_decision VARCHAR(16),
    hr_decision_by INTEGER,
    hr_decision_reason TEXT,
    hr_decision_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_candidate_job UNIQUE (candidate_id, job_id),
    FOREIGN KEY(candidate_id) REFERENCES users (id),
    FOREIGN KEY(job_id) REFERENCES jobs (job_id),
    FOREIGN KEY(hr_decision_by) REFERENCES users (id)
);

CREATE INDEX ix_applications_candidate_id ON applications (candidate_id);

CREATE INDEX ix_applications_job_id ON applications (job_id);

CREATE INDEX ix_applications_status ON applications (status);

CREATE INDEX ix_applications_cv_sha256 ON applications (cv_sha256);

CREATE TABLE chunks (
    id SERIAL NOT NULL,
    doc_type VARCHAR(32) NOT NULL,
    doc_name VARCHAR(255) NOT NULL,
    page INTEGER,
    section VARCHAR(255),
    job_id VARCHAR(64),
    content TEXT NOT NULL,
    embedding VECTOR(1024),
    PRIMARY KEY (id),
    FOREIGN KEY(job_id) REFERENCES jobs (job_id)
);

CREATE INDEX ix_chunks_job_id ON chunks (job_id);

CREATE INDEX ix_chunks_doc_type ON chunks (doc_type);

CREATE TABLE candidate_profiles (
    application_id INTEGER NOT NULL,
    parse_status VARCHAR(24) NOT NULL,
    parsed_json JSONB,
    masked_json JSONB,
    flags JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (application_id),
    FOREIGN KEY(application_id) REFERENCES applications (id)
);

CREATE TABLE scores (
    id SERIAL NOT NULL,
    application_id INTEGER NOT NULL,
    total FLOAT NOT NULL,
    breakdown JSONB NOT NULL,
    evidence JSONB NOT NULL,
    flags JSONB NOT NULL,
    config_version INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(application_id) REFERENCES applications (id)
);

CREATE INDEX ix_scores_application_id ON scores (application_id);

CREATE TABLE status_history (
    id SERIAL NOT NULL,
    application_id INTEGER NOT NULL,
    status VARCHAR(24) NOT NULL,
    actor_id INTEGER,
    actor_role VARCHAR(20) NOT NULL,
    note TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(application_id) REFERENCES applications (id)
);

CREATE INDEX ix_status_history_application_id ON status_history (application_id);

CREATE TABLE interview_slots (
    id SERIAL NOT NULL,
    start_at TIMESTAMP WITH TIME ZONE NOT NULL,
    end_at TIMESTAMP WITH TIME ZONE NOT NULL,
    interviewer VARCHAR(255) NOT NULL,
    booked_application_id INTEGER,
    PRIMARY KEY (id),
    UNIQUE (booked_application_id),
    FOREIGN KEY(booked_application_id) REFERENCES applications (id)
);

CREATE INDEX ix_interview_slots_start_at ON interview_slots (start_at);

ALTER TABLE public.chunks ADD COLUMN tsv tsvector
    GENERATED ALWAYS AS (to_tsvector('simple', coalesce(content, ''))) STORED;
CREATE INDEX chunks_tsv_idx ON public.chunks USING GIN (tsv);
CREATE INDEX chunks_embedding_hnsw ON public.chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX applications_hr_decision_by_idx ON public.applications (hr_decision_by);
CREATE INDEX chunks_job_id_idx ON public.chunks (job_id);

CREATE FUNCTION public.audit_log_immutable() RETURNS trigger
    LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END;
$$;

CREATE TRIGGER audit_log_no_mutation BEFORE UPDATE OR DELETE ON public.audit_log
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_immutable();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON public.audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION public.audit_log_immutable();

REVOKE ALL ON TABLE public.users, public.jobs, public.applications, public.candidate_profiles,
    public.scores, public.status_history, public.audit_log, public.interview_slots, public.chunks
    FROM PUBLIC, anon, authenticated;
