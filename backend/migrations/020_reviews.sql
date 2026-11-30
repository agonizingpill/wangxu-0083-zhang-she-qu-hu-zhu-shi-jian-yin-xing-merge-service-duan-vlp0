CREATE TABLE duration_estimates (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    span text NOT NULL REFERENCES service_spans(code), expected jsonb NOT NULL, corpus_sha256 char(64) NOT NULL
);
CREATE TABLE beneficiary_proofs (
    span text PRIMARY KEY REFERENCES service_spans(code), receipt_ref text NOT NULL UNIQUE,
    received_units int NOT NULL CHECK(received_units>0), recorded_by text NOT NULL
);
