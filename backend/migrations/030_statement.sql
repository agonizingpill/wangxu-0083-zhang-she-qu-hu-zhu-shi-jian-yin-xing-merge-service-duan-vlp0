CREATE TABLE time_statements (
    code text PRIMARY KEY, member text NOT NULL REFERENCES members(code),
    verified_minutes integer NOT NULL CHECK(verified_minutes>0), signed_by text NOT NULL,
    signed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE statement_lines (
    statement text NOT NULL REFERENCES time_statements(code),
    span text NOT NULL UNIQUE REFERENCES service_spans(code),
    estimate bigint NOT NULL REFERENCES duration_estimates(id),
    verified_minutes integer NOT NULL CHECK(verified_minutes>0), exception_note text,
    PRIMARY KEY(statement,span)
);
