"""Issue a closed, nonmonetary volunteer time statement."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import statements

router=APIRouter(tags=["Verified time statements"])


@router.post("/members/{member}/statements",status_code=201)
def sign(member:str,body:statements.Statement,actor=Depends(allow("admin"))):
    with transaction() as conn:
        return statements.sign(conn,member,body,actor["username"])


@router.get("/statements/{code}")
def inspect(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return statements.detail(conn,code)
