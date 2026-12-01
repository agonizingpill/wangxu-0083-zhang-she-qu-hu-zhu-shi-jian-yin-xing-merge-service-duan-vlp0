"""Enter service spans, provenance proof and modeled duration."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain import modeling, spans, witness

router = APIRouter(tags=["Time-bank activities"])


@router.get("/members")
def members(_actor=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT code,circle FROM members WHERE active ORDER BY code").fetchall()


@router.post("/spans", status_code=201)
def draft(body: spans.Activity, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return spans.add(conn, body, actor["username"])


@router.get("/spans/{code}")
def inspect(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return spans.get(conn, code)


@router.post("/spans/{code}/witness", status_code=201)
def proof(code: str, body: witness.Proof, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return witness.accept(conn, code, body, actor["username"])


@router.post("/reference-spans", status_code=201)
def reference(body: modeling.History, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return modeling.register(conn, body)


@router.post("/spans/{code}/estimate", status_code=202)
def forecast(code: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        span = spans.get(conn, code)
        # Pin the version accepted when the task is enqueued; the worker
        # estimates with this model even if a review promotes another one.
        model = modeling.active_model(conn, span["kind"])
        return enqueue(conn, modeling.FIT_JOB, {"span": code, "model_id": model["id"]})


@router.get("/estimates/{ident}")
def get(ident: int, _actor=Depends(allow())):
    with transaction() as conn:
        return modeling.get_estimate(conn, ident)


@router.post("/duration-models/{kind}/bootstrap", status_code=201)
def bootstrap(kind: spans.ServiceKind, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return modeling.bootstrap(conn, kind)


@router.get("/duration-models")
def list_models(kind: spans.ServiceKind | None = None, _actor=Depends(allow())):
    with transaction() as conn:
        return modeling.list_models(conn, kind)


@router.get("/duration-models/{model_id}")
def inspect_model(model_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return modeling.get_model(conn, model_id)


@router.post("/duration-models/{kind}/reviews", status_code=202)
def submit_review(kind: spans.ServiceKind, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return modeling.submit_review(conn, kind)


@router.post("/model-reviews/{review_id}/retry", status_code=202)
def retry_review(review_id: int, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return modeling.retry_review(conn, review_id)


@router.get("/model-reviews")
def list_reviews(kind: spans.ServiceKind | None = None, _actor=Depends(allow())):
    with transaction() as conn:
        return modeling.list_reviews(conn, kind)


@router.get("/model-reviews/{review_id}")
def inspect_review(review_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return modeling.get_review(conn, review_id)
