"""Versioned Theil-Sen duration models and holdout-gated promotion reviews.

A candidate model is fit on a deterministic fit partition of the measured
reference spans and judged on the remaining holdout spans, which never took
part in the fit. Promotion requires full coverage of every holdout sample the
baseline can estimate and a strictly lower median absolute error.
"""
from hashlib import sha256
import json
from statistics import median

import numpy as np
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from sklearn.linear_model import TheilSenRegressor

from core.errors import DomainError
from core.jobs import enqueue
from domain import spans

KINDS = ("books", "supplies")
KIND_LOCK = {"books": 1, "supplies": 2}
MIN_FIT_SUPPORT = 16
HOLDOUT_MODULUS = 5
REVIEW_JOB = "model_review"
FIT_JOB = "duration_fit"


class History(BaseModel):
    code: str = Field(pattern=spans.Code)
    kind: spans.ServiceKind
    units: int = Field(ge=1, le=30)
    distance_km: float = Field(ge=0, le=25, allow_inf_nan=False)
    actual_minutes: float = Field(gt=0, le=480, allow_inf_nan=False)


def register(conn, item):
    return conn.execute(
        "INSERT INTO reference_spans VALUES(%s,%s,%s,%s,%s) RETURNING *",
        (item.code, item.kind, item.units, item.distance_km, item.actual_minutes),
    ).fetchone()


def _digest(rows):
    return sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def _is_holdout(kind, code):
    token = sha256(f"{kind}|{code}".encode()).hexdigest()
    return int(token[:8], 16) % HOLDOUT_MODULUS == 0


def _corpus(conn, kind):
    rows = conn.execute(
        "SELECT code,kind,units,distance_km,actual_minutes FROM reference_spans "
        "WHERE kind=%s ORDER BY code",
        (kind,),
    ).fetchall()
    fit = [row for row in rows if not _is_holdout(kind, row["code"])]
    holdout = [row for row in rows if _is_holdout(kind, row["code"])]
    return rows, fit, holdout


def _fit(rows):
    x = np.array([[row["units"], row["distance_km"]] for row in rows], dtype=float)
    y = np.array([row["actual_minutes"] for row in rows], dtype=float)
    if np.linalg.matrix_rank(x - x.mean(axis=0)) < 2:
        raise DomainError(409, "Service work units or distance lack in-range independent evidence")
    regressor = TheilSenRegressor(random_state=66, max_subpopulation=1500, n_jobs=1).fit(x, y)
    coefficients = {
        "intercept": round(float(regressor.intercept_), 5),
        "minutes_per_unit": round(float(regressor.coef_[0]), 5),
        "minutes_per_km": round(float(regressor.coef_[1]), 5),
    }
    support_min = {"units": float(x[:, 0].min()), "distance_km": float(x[:, 1].min())}
    support_max = {"units": float(x[:, 0].max()), "distance_km": float(x[:, 1].max())}
    return coefficients, support_min, support_max


def _predict(coefficients, support_min, support_max, units, distance_km):
    request = np.array([units, distance_km], dtype=float)
    lower = np.array([support_min["units"], support_min["distance_km"]], dtype=float)
    upper = np.array([support_max["units"], support_max["distance_km"]], dtype=float)
    if np.any(request < lower) or np.any(request > upper):
        return None
    return float(
        coefficients["intercept"]
        + coefficients["minutes_per_unit"] * units
        + coefficients["minutes_per_km"] * distance_km
    )


def active_model(conn, kind, *, lock=False):
    row = conn.execute(
        "SELECT * FROM duration_models WHERE kind=%s AND status='active'"
        + (" FOR UPDATE" if lock else ""),
        (kind,),
    ).fetchone()
    if row is None:
        raise DomainError(409, "No active duration model for this service class; bootstrap one first")
    return row


def get_model(conn, model_id):
    row = conn.execute("SELECT * FROM duration_models WHERE id=%s", (model_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Duration model version not found")
    return row


def list_models(conn, kind=None):
    if kind is None:
        return conn.execute(
            "SELECT * FROM duration_models ORDER BY kind, version DESC"
        ).fetchall()
    return conn.execute(
        "SELECT * FROM duration_models WHERE kind=%s ORDER BY version DESC", (kind,)
    ).fetchall()


def bootstrap(conn, kind):
    """Create the first active model version for a service class."""
    conn.execute("SELECT pg_advisory_xact_lock(884302, %s)", (KIND_LOCK[kind],))
    existing = conn.execute(
        "SELECT id FROM duration_models WHERE kind=%s AND status='active'", (kind,)
    ).fetchone()
    if existing is not None:
        raise DomainError(409, "An active duration model already exists for this service class")
    _all_rows, fit, _holdout = _corpus(conn, kind)
    if len(fit) < MIN_FIT_SUPPORT:
        raise DomainError(409, "This service class lacks 16 measured work periods for model fitting")
    coefficients, support_min, support_max = _fit(fit)
    row = conn.execute(
        "INSERT INTO duration_models(kind,version,coefficients,support_min,support_max,"
        "support_count,fit_codes,corpus_sha256) VALUES(%s,1,%s,%s,%s,%s,%s,%s) RETURNING *",
        (
            kind, Jsonb(coefficients), Jsonb(support_min), Jsonb(support_max),
            len(fit), Jsonb([row["code"] for row in fit]), _digest(fit),
        ),
    ).fetchone()
    return row


def submit_review(conn, kind):
    """Register a candidate review for the current fit corpus and queue it."""
    baseline = active_model(conn, kind)
    _all_rows, fit, holdout = _corpus(conn, kind)
    if len(fit) < MIN_FIT_SUPPORT:
        raise DomainError(409, "This service class lacks 16 measured work periods for model fitting")
    if not holdout:
        raise DomainError(409, "The measured corpus has no holdout samples for a model review")
    fit_digest, holdout_digest = _digest(fit), _digest(holdout)
    duplicate = conn.execute(
        "SELECT id,status FROM model_reviews WHERE kind=%s AND fit_corpus_sha256=%s",
        (kind, fit_digest),
    ).fetchone()
    if duplicate is not None:
        raise DomainError(409, f"This candidate was already accepted for review {duplicate['id']}")
    row = conn.execute(
        "INSERT INTO model_reviews(kind,baseline_model,fit_corpus_sha256,holdout_corpus_sha256,"
        "fit_codes,holdout_codes) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *",
        (
            kind, baseline["id"], fit_digest, holdout_digest,
            Jsonb([item["code"] for item in fit]),
            Jsonb([item["code"] for item in holdout]),
        ),
    ).fetchone()
    job = enqueue(conn, REVIEW_JOB, {"review_id": row["id"]})
    conn.execute("UPDATE model_reviews SET job_id=%s WHERE id=%s", (job["id"], row["id"]))
    return row


def _snapshot_rows(conn, codes):
    rows = conn.execute(
        "SELECT code,kind,units,distance_km,actual_minutes FROM reference_spans "
        "WHERE code = ANY(%s) ORDER BY code",
        (codes,),
    ).fetchall()
    if len(rows) != len(codes):
        raise DomainError(409, "Measured reference spans referenced by the review are missing")
    return rows


def _evaluate(coefficients, support_min, support_max, samples):
    predictions = []
    for sample in samples:
        predicted = _predict(
            coefficients, support_min, support_max,
            sample["units"], sample["distance_km"],
        )
        if predicted is None:
            predictions.append(None)
        else:
            predictions.append((sample, predicted, abs(sample["actual_minutes"] - predicted)))
    return predictions


def process_review(conn, review_id):
    """Worker entry point: evaluate the candidate and promote it when it wins."""
    review = conn.execute(
        "SELECT * FROM model_reviews WHERE id=%s FOR UPDATE", (review_id,)
    ).fetchone()
    if review is None:
        raise DomainError(404, "Model review not found")
    if review["status"] not in ("queued", "running"):
        return review_summary(conn, review_id)
    conn.execute("UPDATE model_reviews SET status='running' WHERE id=%s", (review_id,))
    kind = review["kind"]
    try:
        fit = _snapshot_rows(conn, review["fit_codes"])
        holdout = _snapshot_rows(conn, review["holdout_codes"])
        if _digest(fit) != review["fit_corpus_sha256"] or _digest(holdout) != review["holdout_corpus_sha256"]:
            raise DomainError(409, "Reference corpus no longer matches the accepted candidate snapshot")
        coefficients, support_min, support_max = _fit(fit)
        baseline = get_model(conn, review["baseline_model"])
        baseline_predictions = _evaluate(
            baseline["coefficients"], baseline["support_min"], baseline["support_max"], holdout,
        )
        candidate_predictions = _evaluate(
            coefficients, support_min, support_max, holdout,
        )
        baseline_evaluable = [item for item in baseline_predictions if item is not None]
        candidate_by_code = {
            item[0]["code"]: item for item in candidate_predictions if item is not None
        }
        missed = [item[0]["code"] for item in baseline_evaluable
                  if item[0]["code"] not in candidate_by_code]
        metrics = {
            "holdout_total": len(holdout),
            "baseline_evaluable": len(baseline_evaluable),
            "candidate_evaluable": len(candidate_by_code),
            "baseline_median_abs_error": None,
            "candidate_median_abs_error": None,
            "missed_samples": missed,
            "decision_reason": None,
        }
        if not baseline_evaluable:
            metrics["decision_reason"] = "Baseline cannot estimate any holdout sample"
            return _finish_rejected(conn, review, coefficients, support_min, support_max, metrics)
        baseline_median = median(item[2] for item in baseline_evaluable)
        candidate_errors = [
            candidate_by_code[item[0]["code"]][2] for item in baseline_evaluable
            if item[0]["code"] in candidate_by_code
        ]
        metrics["baseline_median_abs_error"] = round(float(baseline_median), 3)
        if missed:
            metrics["candidate_median_abs_error"] = (
                round(float(median(candidate_errors)), 3) if candidate_errors else None
            )
            metrics["decision_reason"] = "Candidate misses holdout samples the baseline can estimate"
            return _finish_rejected(conn, review, coefficients, support_min, support_max, metrics)
        candidate_median = median(candidate_errors)
        metrics["candidate_median_abs_error"] = round(float(candidate_median), 3)
        if not candidate_median < baseline_median:
            metrics["decision_reason"] = "Median absolute error did not improve"
            return _finish_rejected(conn, review, coefficients, support_min, support_max, metrics)
        return _promote(conn, review, fit, coefficients, support_min, support_max, metrics)
    except DomainError as exc:
        conn.execute(
            "UPDATE model_reviews SET status='failed', failure_reason=%s WHERE id=%s",
            (exc.detail, review_id),
        )
        return review_summary(conn, review_id)


def review_summary(conn, review_id):
    """JSON-safe view of a review (job results cannot carry datetime objects)."""
    review = conn.execute("SELECT * FROM model_reviews WHERE id=%s", (review_id,)).fetchone()
    if review is None:
        raise DomainError(404, "Model review not found")
    review["created_at"] = review["created_at"].isoformat()
    if review["decided_at"] is not None:
        review["decided_at"] = review["decided_at"].isoformat()
    return review


def _finish_rejected(conn, review, coefficients, support_min, support_max, metrics):
    conn.execute(
        "UPDATE model_reviews SET status='rejected', candidate_coefficients=%s, "
        "candidate_support_min=%s, candidate_support_max=%s, metrics=%s, decided_at=now() "
        "WHERE id=%s",
        (
            Jsonb(coefficients), Jsonb(support_min), Jsonb(support_max),
            Jsonb(metrics), review["id"],
        ),
    )
    return review_summary(conn, review["id"])


def _promote(conn, review, fit, coefficients, support_min, support_max, metrics):
    kind = review["kind"]
    conn.execute("SELECT pg_advisory_xact_lock(884302, %s)", (KIND_LOCK[kind],))
    current = conn.execute(
        "SELECT id FROM duration_models WHERE kind=%s AND status='active'", (kind,)
    ).fetchone()
    if current is None or current["id"] != review["baseline_model"]:
        conn.execute(
            "UPDATE model_reviews SET status='superseded', metrics=%s, decided_at=now() "
            "WHERE id=%s",
            (Jsonb(metrics), review["id"]),
        )
        return review_summary(conn, review["id"])
    next_version = conn.execute(
        "SELECT COALESCE(MAX(version),0)+1 AS next FROM duration_models WHERE kind=%s", (kind,)
    ).fetchone()["next"]
    # Retire the baseline first: the partial unique index allows at most one
    # active model per service class at any committed instant.
    conn.execute(
        "UPDATE duration_models SET status='retired' WHERE id=%s", (review["baseline_model"],)
    )
    conn.execute(
        "INSERT INTO duration_models(kind,version,coefficients,support_min,support_max,"
        "support_count,fit_codes,corpus_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            kind, next_version, Jsonb(coefficients), Jsonb(support_min), Jsonb(support_max),
            len(fit), Jsonb([row["code"] for row in fit]), _digest(fit),
        ),
    )
    conn.execute(
        "UPDATE model_reviews SET status='superseded', decided_at=now() "
        "WHERE kind=%s AND status IN ('queued','running') AND id <> %s",
        (kind, review["id"]),
    )
    conn.execute(
        "UPDATE model_reviews SET status='promoted', candidate_coefficients=%s, "
        "candidate_support_min=%s, candidate_support_max=%s, metrics=%s, decided_at=now() "
        "WHERE id=%s",
        (
            Jsonb(coefficients), Jsonb(support_min), Jsonb(support_max),
            Jsonb(metrics), review["id"],
        ),
    )
    return review_summary(conn, review["id"])


def retry_review(conn, review_id):
    """Re-queue an interrupted review. A decided candidate can never run again."""
    review = conn.execute(
        "SELECT * FROM model_reviews WHERE id=%s FOR UPDATE", (review_id,)
    ).fetchone()
    if review is None:
        raise DomainError(404, "Model review not found")
    if review["status"] in ("promoted", "rejected", "superseded"):
        raise DomainError(409, "A decided model review cannot be retried; the candidate only takes effect once")
    if review["job_id"] is not None:
        job = conn.execute("SELECT status FROM jobs WHERE id=%s", (review["job_id"],)).fetchone()
        if job is not None and job["status"] == "queued":
            raise DomainError(409, "Model review is already queued")
    job = enqueue(conn, REVIEW_JOB, {"review_id": review_id})
    return conn.execute(
        "UPDATE model_reviews SET status='queued', failure_reason=NULL, job_id=%s "
        "WHERE id=%s RETURNING *",
        (job["id"], review_id),
    ).fetchone()


def list_reviews(conn, kind=None):
    if kind is None:
        return conn.execute("SELECT * FROM model_reviews ORDER BY id DESC").fetchall()
    return conn.execute(
        "SELECT * FROM model_reviews WHERE kind=%s ORDER BY id DESC", (kind,)
    ).fetchall()


def get_review(conn, review_id):
    row = conn.execute("SELECT * FROM model_reviews WHERE id=%s", (review_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Model review not found")
    return row


def estimate(conn, code, model_id=None):
    """Produce an estimate pinned to the model version accepted at enqueue time."""
    span = spans.get(conn, code)
    if model_id is None:
        model = active_model(conn, span["kind"])
    else:
        model = get_model(conn, model_id)
        if model["kind"] != span["kind"]:
            raise DomainError(409, "Duration model version belongs to another service class")
    expected = _predict(
        model["coefficients"], model["support_min"], model["support_max"],
        span["units"], span["distance_km"],
    )
    if expected is None:
        raise DomainError(409, "Service work units or distance lack in-range independent evidence")
    payload = {
        "expected_minutes": round(expected, 3),
        "support": model["support_count"],
        "minutes_per_unit": model["coefficients"]["minutes_per_unit"],
        "minutes_per_km": model["coefficients"]["minutes_per_km"],
        "model_version": model["version"],
    }
    return conn.execute(
        "INSERT INTO duration_estimates(span,expected,corpus_sha256,model_id) "
        "VALUES(%s,%s,%s,%s) RETURNING *",
        (code, Jsonb(payload), model["corpus_sha256"], model["id"]),
    ).fetchone()


def get_estimate(conn, ident):
    row = conn.execute(
        "SELECT e.*, m.kind AS model_kind, m.version AS model_version, m.status AS model_status "
        "FROM duration_estimates e JOIN duration_models m ON m.id=e.model_id WHERE e.id=%s",
        (ident,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Service duration estimate not found")
    return row
