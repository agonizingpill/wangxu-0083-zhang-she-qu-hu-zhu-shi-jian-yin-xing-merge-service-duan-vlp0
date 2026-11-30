"""Represent independently verifiable field service periods."""
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from core.errors import DomainError

Code = r"^[A-Z0-9-]{3,30}$"
ServiceKind = Literal["books","supplies"]


class Activity(BaseModel):
    code: str = Field(pattern=Code)
    member: str = Field(pattern=Code)
    beneficiary: str = Field(pattern=Code)
    kind: ServiceKind
    started_at: AwareDatetime
    ended_at: AwareDatetime
    units: int = Field(ge=1,le=30)
    distance_km: float = Field(ge=0,le=25,allow_inf_nan=False)

    @model_validator(mode="after")
    def activity_window(self):
        length=(self.ended_at-self.started_at).total_seconds()
        if not 60<=length<=480*60 or length%60!=0 or self.member==self.beneficiary:
            raise ValueError("A service span needs different residents and whole minutes between 1 and 480")
        return self


def member(conn,code,*,lock=False):
    sql="SELECT * FROM members WHERE code=%s AND active"
    row=conn.execute(sql+(" FOR UPDATE" if lock else ""),(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Active community participant not registered")
    return row


def add(conn,body,actor):
    sender=member(conn,body.member)
    receiver=member(conn,body.beneficiary)
    if sender["circle"]!=receiver["circle"]:
        raise DomainError(409,"Service time can only be recorded within the same mutual-aid circle")
    return conn.execute(
        "INSERT INTO service_spans VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (body.code,body.member,body.beneficiary,body.kind,body.started_at,body.ended_at,
         body.units,body.distance_km,actor),
    ).fetchone()


def get(conn,code):
    row=conn.execute("SELECT * FROM service_spans WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Recorded service span not found")
    return row


def minutes(span):
    return int((span["ended_at"]-span["started_at"]).total_seconds()//60)
