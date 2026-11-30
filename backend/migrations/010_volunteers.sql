CREATE TABLE members (
    code text PRIMARY KEY, circle text NOT NULL, active boolean NOT NULL DEFAULT true
);
CREATE TABLE service_spans (
    code text PRIMARY KEY, member text NOT NULL REFERENCES members(code),
    beneficiary text NOT NULL REFERENCES members(code), kind text NOT NULL CHECK(kind IN('books','supplies')),
    started_at timestamptz NOT NULL, ended_at timestamptz NOT NULL, units int NOT NULL CHECK(units>0),
    distance_km real NOT NULL CHECK(distance_km>=0), filed_by text NOT NULL,
    CHECK(member<>beneficiary), CHECK(ended_at>started_at)
);
CREATE TABLE reference_spans (
    code text PRIMARY KEY, kind text NOT NULL CHECK(kind IN('books','supplies')),
    units int NOT NULL CHECK(units>0), distance_km real NOT NULL CHECK(distance_km>=0),
    actual_minutes real NOT NULL CHECK(actual_minutes>0)
);
