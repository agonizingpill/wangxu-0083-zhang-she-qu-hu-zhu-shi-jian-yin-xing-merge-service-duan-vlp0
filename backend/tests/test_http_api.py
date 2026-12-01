"""HTTP surface: role checks, review endpoints, version-tagged estimates, statements."""


def test_review_endpoints_require_admin(app, seeded, auth):
    review_resp = app.post(
        "/duration-models/books/reviews", headers={"Authorization": auth["operator"]}
    )
    assert review_resp.status_code == 403
    bootstrap_resp = app.post(
        "/duration-models/books/bootstrap", headers={"Authorization": auth["viewer"]}
    )
    assert bootstrap_resp.status_code == 403
    # Read access is open to every authenticated role.
    listing = app.get("/duration-models", headers={"Authorization": auth["viewer"]})
    assert listing.status_code == 200
    assert {row["kind"] for row in listing.json()} == {"books", "supplies"}
    reviews = app.get("/model-reviews", headers={"Authorization": auth["operator"]})
    assert reviews.status_code == 200


def test_estimate_endpoint_pins_active_model_and_returns_version(app, seeded, auth, monkeypatch):
    # Run the worker inline by draining jobs after each enqueue through the DB.
    from core.db import transaction
    from domain.tasks import run
    from psycopg.types.json import Jsonb

    app.post(
        "/spans",
        headers={"Authorization": auth["operator"]},
        json={
            "code": "SPAN-H1", "member": "MEM-LIN", "beneficiary": "MEM-SU",
            "kind": "books", "started_at": "2026-12-01T09:00:00Z",
            "ended_at": "2026-12-01T09:36:00Z", "units": 5, "distance_km": 3.0,
        },
    ).raise_for_status()

    enqueued = app.post(
        "/spans/SPAN-H1/estimate", headers={"Authorization": auth["operator"]}
    )
    assert enqueued.status_code == 202
    job_id = enqueued.json()["id"]

    with transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
        assert job["payload"]["model_id"] is not None  # pinned at enqueue time
        conn.execute(
            "UPDATE jobs SET status='succeeded', result=%s, completed_at=now() WHERE id=%s",
            (Jsonb(run(conn, job["kind"], job["payload"])), job_id),
        )

    detail = app.get(f"/jobs/{job_id}", headers={"Authorization": auth["viewer"]}).json()
    estimate_id = detail["result"]["id"]
    estimate = app.get(f"/estimates/{estimate_id}", headers={"Authorization": auth["viewer"]})
    assert estimate.status_code == 200
    body = estimate.json()
    assert body["model_version"] == 1
    assert body["model_status"] == "active"
    assert body["expected"]["model_version"] == 1
    assert body["model_id"] is not None


def test_review_submit_and_retry_flow_over_http(app, seeded, auth):
    resp = app.post(
        "/duration-models/books/reviews", headers={"Authorization": auth["admin"]}
    )
    assert resp.status_code == 202
    review_id = resp.json()["id"]

    detail = app.get(f"/model-reviews/{review_id}", headers={"Authorization": auth["admin"]})
    assert detail.status_code == 200
    assert detail.json()["status"] == "queued"

    # Duplicate candidate on the unchanged corpus is refused.
    duplicate = app.post(
        "/duration-models/books/reviews", headers={"Authorization": auth["admin"]}
    )
    assert duplicate.status_code == 409

    retry = app.post(
        f"/model-reviews/{review_id}/retry", headers={"Authorization": auth["admin"]}
    )
    # A queued job already exists, so retry is a conflict, not a second job.
    assert retry.status_code == 409
    assert app.get("/model-reviews", headers={"Authorization": auth["admin"]}).json()[0]["id"] == review_id


def test_full_statement_flow_uses_versioned_estimate(app, seeded, auth):
    from core.db import transaction
    from domain.tasks import run
    from psycopg.types.json import Jsonb

    app.post(
        "/spans",
        headers={"Authorization": auth["operator"]},
        json={
            "code": "SPAN-S1", "member": "MEM-LIN", "beneficiary": "MEM-SU",
            "kind": "books", "started_at": "2026-12-15T09:00:00Z",
            "ended_at": "2026-12-15T09:36:00Z", "units": 5, "distance_km": 3.0,
        },
    ).raise_for_status()
    app.post(
        "/spans/SPAN-S1/witness",
        headers={"Authorization": auth["operator"]},
        json={"beneficiary": "MEM-SU", "receipt_ref": "RCPT-S1", "received_units": 5},
    ).raise_for_status()
    job = app.post(
        "/spans/SPAN-S1/estimate", headers={"Authorization": auth["operator"]}
    ).json()

    with transaction() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=%s", (job["id"],)).fetchone()
        estimate = run(conn, row["kind"], row["payload"])
        estimate_id = estimate["id"]

    # The estimate row is pinned to an actual model version.
    with transaction() as conn:
        stored = conn.execute("SELECT model_id FROM duration_estimates WHERE id=%s",
                              (estimate_id,)).fetchone()
        assert stored["model_id"] is not None

    statement = app.post(
        "/members/MEM-LIN/statements",
        headers={"Authorization": auth["admin"]},
        json={"code": "TIME-728", "lines": [{"span": "SPAN-S1", "estimate": estimate_id}]},
    )
    assert statement.status_code == 201, statement.text
    body = statement.json()
    assert body["verified_minutes"] == 36
    assert body["lines"][0]["span"] == "SPAN-S1"


def test_bootstrap_is_idempotent_per_kind(app, seeded, auth):
    again = app.post(
        "/duration-models/books/bootstrap", headers={"Authorization": auth["admin"]}
    )
    assert again.status_code == 409


def test_reference_spans_still_registered_by_admin_only(app, seeded, auth):
    allowed = app.post(
        "/reference-spans",
        headers={"Authorization": auth["admin"]},
        json={
            "code": "BOOK-NEW1", "kind": "books", "units": 4,
            "distance_km": 2.5, "actual_minutes": 33.5,
        },
    )
    assert allowed.status_code == 201
    denied = app.post(
        "/reference-spans",
        headers={"Authorization": auth["operator"]},
        json={
            "code": "BOOK-NEW2", "kind": "books", "units": 4,
            "distance_km": 2.5, "actual_minutes": 33.5,
        },
    )
    assert denied.status_code == 403
