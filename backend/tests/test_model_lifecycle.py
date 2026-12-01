"""Review gate rules: holdout comparison, coverage, concurrency, retry, one-shot effect."""
from hashlib import sha256

import pytest

from core.errors import DomainError
from domain import modeling


def holdout_codes(kind, count, prefix="T"):
    codes, i = [], 0
    while len(codes) < count:
        code = f"{prefix}{i:03d}"
        if modeling._is_holdout(kind, code):
            codes.append(code)
        i += 1
    return codes


def fit_codes(kind, count, prefix="T"):
    codes, i = [], 0
    while len(codes) < count:
        code = f"F{prefix}{i:03d}"
        if not modeling._is_holdout(kind, code):
            codes.append(code)
        i += 1
    return codes


def insert_rows(conn, kind, specs):
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO reference_spans VALUES(%s,%s,%s,%s,%s)",
            [(code, kind, units, distance, minutes) for code, units, distance, minutes in specs],
        )


def replace_baseline(conn, kind, coefficients, support_min, support_max, count=16):
    conn.execute("UPDATE duration_models SET status='retired' WHERE kind=%s", (kind,))
    return conn.execute(
        "INSERT INTO duration_models(kind,version,coefficients,support_min,support_max,"
        "support_count,fit_codes,corpus_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (kind, 99, _json(coefficients), _json(support_min), _json(support_max),
         count, _json([]), sha256(b"baseline").hexdigest()),
    ).fetchone()


def _json(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)


def clean_corpus(conn, kind="books"):
    """16 fit rows + 6 holdout rows, all exactly on y = 10 + 4*units + 3*km."""
    fit = []
    for i, code in enumerate(fit_codes(kind, 16)):
        units, distance = 1 + (i % 8), 1.0 + (i % 6)
        fit.append((code, units, distance, round(10 + 4 * units + 3 * distance, 3)))
    hold = []
    for i, code in enumerate(holdout_codes(kind, 6)):
        units, distance = 2 + (i % 6), 1.5 + (i % 5)
        hold.append((code, units, distance, round(10 + 4 * units + 3 * distance, 3)))
    insert_rows(conn, kind, fit + hold)
    return fit, hold


def test_seed_bootstraps_one_active_model_per_kind(seeded):
    rows = seeded.execute("SELECT kind, version, status FROM duration_models ORDER BY kind").fetchall()
    assert rows == [
        {"kind": "books", "version": 1, "status": "active"},
        {"kind": "supplies", "version": 1, "status": "active"},
    ]


def test_identical_corpus_is_rejected_median_not_strictly_lower(seeded, run_jobs):
    review = modeling.submit_review(seeded, "books")
    assert review["status"] == "queued"
    run_jobs(seeded)
    finished = modeling.get_review(seeded, review["id"])
    assert finished["status"] == "rejected"
    metrics = finished["metrics"]
    assert metrics["missed_samples"] == []
    assert metrics["candidate_median_abs_error"] == metrics["baseline_median_abs_error"]
    assert metrics["decision_reason"] == "Median absolute error did not improve"
    # Baseline stays in charge; no new model version appeared.
    active = modeling.active_model(seeded, "books")
    assert active["version"] == 1


def test_same_candidate_cannot_be_submitted_twice(seeded, run_jobs):
    first = modeling.submit_review(seeded, "books")
    run_jobs(seeded)
    assert modeling.get_review(seeded, first["id"])["status"] == "rejected"
    with pytest.raises(DomainError) as exc:
        modeling.submit_review(seeded, "books")
    assert exc.value.status == 409
    # Only one review row exists for this corpus.
    assert seeded.execute("SELECT count(*) AS n FROM model_reviews").fetchone()["n"] == 1


def test_promotion_requires_lower_median_and_switches_baseline(seeded, run_jobs):
    kind = "books"
    seeded.execute("DELETE FROM reference_spans WHERE kind=%s", (kind,))
    clean_corpus(seeded, kind)
    # A deliberately weak baseline: slope on units is half the true value.
    bad = {"intercept": 10.0, "minutes_per_unit": 2.0, "minutes_per_km": 3.0}
    baseline = replace_baseline(
        seeded, kind, bad,
        {"units": 1.0, "distance_km": 1.0}, {"units": 10.0, "distance_km": 9.0},
    )
    review = modeling.submit_review(seeded, kind)
    run_jobs(seeded)
    finished = modeling.get_review(seeded, review["id"])
    assert finished["status"] == "promoted", finished["failure_reason"]
    assert finished["metrics"]["baseline_median_abs_error"] > 0
    assert (finished["metrics"]["candidate_median_abs_error"]
            < finished["metrics"]["baseline_median_abs_error"])
    active = modeling.active_model(seeded, kind)
    assert active["version"] == 100  # baseline used version 99
    assert active["coefficients"]["minutes_per_unit"] == pytest.approx(4.0, abs=0.01)
    retired = modeling.get_model(seeded, baseline["id"])
    assert retired["status"] == "retired"


def test_coverage_gate_rejects_candidate_missing_baseline_samples(seeded, run_jobs):
    kind = "supplies"
    seeded.execute("DELETE FROM reference_spans WHERE kind=%s", (kind,))
    # Fit rows stay in a narrow band; holdout rows sit outside that band.
    fit_specs = []
    for i, code in enumerate(fit_codes(kind, 16)):
        units, distance = 2 + (i % 3), 2.0 + 0.2 * (i % 4)
        fit_specs.append((code, units, distance, round(10 + 4 * units + 3 * distance, 3)))
    hold_specs = []
    for i, code in enumerate(holdout_codes(kind, 6)):
        units, distance = 7 + i, 6.0 + i  # beyond the candidate fit support range
        hold_specs.append((code, units, distance, round(10 + 4 * units + 3 * distance, 3)))
    insert_rows(seeded, kind, fit_specs + hold_specs)
    # Wide-support baseline can evaluate every holdout row.
    replace_baseline(
        seeded, kind,
        {"intercept": 10.0, "minutes_per_unit": 4.0, "minutes_per_km": 3.0},
        {"units": 1.0, "distance_km": 1.0}, {"units": 12.0, "distance_km": 12.0},
    )
    review = modeling.submit_review(seeded, kind)
    run_jobs(seeded)
    finished = modeling.get_review(seeded, review["id"])
    assert finished["status"] == "rejected"
    assert sorted(finished["metrics"]["missed_samples"]) == sorted(
        code for code, *_ in hold_specs
    )
    assert finished["metrics"]["decision_reason"].startswith("Candidate misses")
    # Weak candidate coefficients are still recorded for the audit trail.
    assert finished["candidate_support_max"]["units"] < 7


def test_concurrent_reviews_are_void_when_baseline_switches(seeded, run_jobs):
    kind = "books"
    seeded.execute("DELETE FROM reference_spans WHERE kind=%s", (kind,))
    clean_corpus(seeded, kind)
    replace_baseline(
        seeded, kind,
        {"intercept": 10.0, "minutes_per_unit": 2.0, "minutes_per_km": 3.0},
        {"units": 1.0, "distance_km": 1.0}, {"units": 10.0, "distance_km": 9.0},
    )
    # Two candidates against the same baseline. The UNIQUE(kind, fit_corpus_sha256)
    # guard blocks identical corpus, so give the second one one extra fit row.
    first = modeling.submit_review(seeded, kind)
    extra = fit_codes(kind, 1, prefix="X")[0]
    insert_rows(seeded, kind, [(extra, 3, 3.0, 31.0)])
    second = modeling.submit_review(seeded, kind)
    assert first["baseline_model"] == second["baseline_model"]

    run_jobs(seeded)
    assert modeling.get_review(seeded, first["id"])["status"] == "promoted"
    assert modeling.get_review(seeded, second["id"])["status"] == "superseded"


def test_interrupted_review_retries_but_promoted_candidate_runs_once(seeded, run_jobs):
    kind = "books"
    seeded.execute("DELETE FROM reference_spans WHERE kind=%s", (kind,))
    fit, hold = clean_corpus(seeded, kind)
    replace_baseline(
        seeded, kind,
        {"intercept": 10.0, "minutes_per_unit": 2.0, "minutes_per_km": 3.0},
        {"units": 1.0, "distance_km": 1.0}, {"units": 10.0, "distance_km": 9.0},
    )
    review = modeling.submit_review(seeded, kind)
    # Simulate an interrupted worker: a referenced measured span disappears.
    missing_code, missing_row = fit[0][0], fit[0]
    seeded.execute("DELETE FROM reference_spans WHERE code=%s", (missing_code,))
    run_jobs(seeded)
    failed = modeling.get_review(seeded, review["id"])
    assert failed["status"] == "failed"
    assert failed["failure_reason"]

    # Retrying a decided candidate is refused; a failed one is re-queued.
    with pytest.raises(DomainError):
        modeling.retry_review(seeded, review["id"] + 999)
    retried = modeling.retry_review(seeded, review["id"])
    assert retried["status"] == "queued"
    # Re-queue is idempotent while a queued job already exists.
    with pytest.raises(DomainError):
        modeling.retry_review(seeded, review["id"])

    # Repair the corpus and let the retry run.
    insert_rows(seeded, kind, [missing_row])
    run_jobs(seeded)
    promoted = modeling.get_review(seeded, review["id"])
    assert promoted["status"] == "promoted"

    # The same candidate can never take effect a second time.
    with pytest.raises(DomainError) as exc:
        modeling.retry_review(seeded, review["id"])
    assert exc.value.status == 409
    assert seeded.execute(
        "SELECT count(*) AS n FROM duration_models WHERE kind=%s AND status='active'", (kind,)
    ).fetchone()["n"] == 1


def test_estimate_jobs_keep_the_version_accepted_at_enqueue(seeded, run_jobs):
    kind = "books"
    v1 = modeling.active_model(seeded, kind)
    seeded.execute(
        "INSERT INTO members(code,circle) VALUES('MEM-A','Park South'),('MEM-B','Park South') "
        "ON CONFLICT DO NOTHING"
    )
    seeded.execute(
        "INSERT INTO service_spans VALUES('SPAN-1','MEM-A','MEM-B','books',"
        "'2026-12-01T09:00:00Z','2026-12-01T09:36:00Z',5,3.0,'op')"
    )

    # Promote a new baseline while no estimate job is queued yet.
    seeded.execute("DELETE FROM reference_spans WHERE kind=%s", (kind,))
    clean_corpus(seeded, kind)
    replace_baseline(
        seeded, kind,
        {"intercept": 10.0, "minutes_per_unit": 2.0, "minutes_per_km": 3.0},
        {"units": 1.0, "distance_km": 1.0}, {"units": 10.0, "distance_km": 9.0},
    )
    review = modeling.submit_review(seeded, kind)
    run_jobs(seeded)
    assert modeling.get_review(seeded, review["id"])["status"] == "promoted"
    assert modeling.active_model(seeded, kind)["id"] != v1["id"]

    # A job enqueued for the retired v1 still computes against that pinned version.
    from core.jobs import enqueue

    job = enqueue(seeded, modeling.FIT_JOB, {"span": "SPAN-1", "model_id": v1["id"]})
    run_jobs(seeded)
    estimate_id = seeded.execute(
        "SELECT result FROM jobs WHERE id=%s", (job["id"],)
    ).fetchone()["result"]["id"]
    estimate = modeling.get_estimate(seeded, estimate_id)
    assert estimate["model_id"] == v1["id"]
    assert estimate["model_version"] == 1
    assert estimate["expected"]["model_version"] == 1

    # A freshly enqueued estimate without a pin uses the new baseline.
    job2 = enqueue(seeded, modeling.FIT_JOB, {"span": "SPAN-1"})
    run_jobs(seeded)
    estimate2 = modeling.get_estimate(
        seeded, seeded.execute("SELECT result FROM jobs WHERE id=%s", (job2["id"],)).fetchone()["result"]["id"]
    )
    assert estimate2["model_id"] == modeling.active_model(seeded, kind)["id"]
    assert estimate2["model_version"] == 100
