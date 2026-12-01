"""Queue entry points for robust service duration fitting and model reviews."""
from core.errors import DomainError
from domain import modeling


def run(conn, kind, payload):
    if kind == modeling.FIT_JOB:
        return modeling.estimate(conn, payload["span"], payload.get("model_id"))
    if kind == modeling.REVIEW_JOB:
        return modeling.process_review(conn, payload["review_id"])
    raise DomainError(422, "Unexpected time-bank modeling job")
