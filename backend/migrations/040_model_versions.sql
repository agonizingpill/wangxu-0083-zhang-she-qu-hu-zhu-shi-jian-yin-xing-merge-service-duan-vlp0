CREATE TABLE duration_models (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK(kind IN ('books','supplies')),
    version integer NOT NULL CHECK(version > 0),
    coefficients jsonb NOT NULL,
    support_min jsonb NOT NULL,
    support_max jsonb NOT NULL,
    support_count integer NOT NULL CHECK(support_count >= 16),
    fit_codes jsonb NOT NULL,
    corpus_sha256 char(64) NOT NULL,
    status text NOT NULL CHECK(status IN ('active','retired')) DEFAULT 'active',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(kind, version)
);
CREATE UNIQUE INDEX duration_models_active_kind ON duration_models(kind) WHERE status = 'active';

CREATE TABLE model_reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK(kind IN ('books','supplies')),
    baseline_model bigint NOT NULL REFERENCES duration_models(id),
    fit_corpus_sha256 char(64) NOT NULL,
    holdout_corpus_sha256 char(64) NOT NULL,
    fit_codes jsonb NOT NULL,
    holdout_codes jsonb NOT NULL,
    candidate_coefficients jsonb,
    candidate_support_min jsonb,
    candidate_support_max jsonb,
    metrics jsonb,
    job_id bigint REFERENCES jobs(id),
    status text NOT NULL CHECK(status IN ('queued','running','promoted','rejected','failed','superseded'))
        NOT NULL DEFAULT 'queued',
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    UNIQUE(kind, fit_corpus_sha256)
);
CREATE INDEX model_reviews_open ON model_reviews(kind) WHERE status = 'queued';

ALTER TABLE duration_estimates ADD COLUMN model_id bigint REFERENCES duration_models(id);
