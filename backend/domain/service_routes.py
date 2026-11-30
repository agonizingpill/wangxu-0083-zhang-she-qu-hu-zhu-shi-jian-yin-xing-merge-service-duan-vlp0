"""Enter service spans, provenance proof and modeled duration."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain import duration,spans,witness

router=APIRouter(tags=["Time-bank activities"])


@router.get("/members")
def members(_actor=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT code,circle FROM members WHERE active ORDER BY code").fetchall()


@router.post("/spans",status_code=201)
def draft(body:spans.Activity,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return spans.add(conn,body,actor["username"])


@router.get("/spans/{code}")
def inspect(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return spans.get(conn,code)


@router.post("/spans/{code}/witness",status_code=201)
def proof(code:str,body:witness.Proof,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return witness.accept(conn,code,body,actor["username"])


@router.post("/reference-spans",status_code=201)
def reference(body:duration.History,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return duration.register(conn,body)


@router.post("/spans/{code}/estimate",status_code=202)
def forecast(code:str,_actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        spans.get(conn,code)
        return enqueue(conn,"duration_fit",{"span":code})


@router.get("/estimates/{ident}")
def get(ident:int,_actor=Depends(allow())):
    with transaction() as conn:
        return duration.get(conn,ident)
