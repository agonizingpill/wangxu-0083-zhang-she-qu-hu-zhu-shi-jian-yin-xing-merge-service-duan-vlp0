"""Record receipt of every stated service unit by the right beneficiary."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain import spans


class Proof(BaseModel):
    beneficiary: str = Field(pattern=spans.Code)
    receipt_ref: str = Field(pattern=spans.Code)
    received_units: int = Field(ge=1,le=30)


def accept(conn, code, body, actor):
    span=spans.get(conn,code)
    if body.beneficiary!=span["beneficiary"] or body.received_units!=span["units"]:
        raise DomainError(409,"Beneficiary and received units must match the finished span")
    return conn.execute(
        "INSERT INTO beneficiary_proofs VALUES(%s,%s,%s,%s) RETURNING *",
        (code,body.receipt_ref,body.received_units,actor),
    ).fetchone()
