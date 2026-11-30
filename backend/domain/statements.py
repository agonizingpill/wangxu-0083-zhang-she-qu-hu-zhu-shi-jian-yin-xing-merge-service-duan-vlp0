"""Merge independently witnessed spans into a unique time-bank statement."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain import settlement_rules, spans


class Line(BaseModel):
    span: str = Field(pattern=spans.Code)
    estimate: int = Field(gt=0)
    exception_note: str | None = Field(default=None,min_length=8,max_length=200)


class Statement(BaseModel):
    code: str = Field(pattern=spans.Code)
    lines: list[Line] = Field(min_length=1,max_length=12)


def sign(conn,code,body,actor):
    spans.member(conn,code,lock=True)
    if len({row.span for row in body.lines})!=len(body.lines):
        raise DomainError(409,"A statement cannot include the same service span twice")
    matches=[(row,*settlement_rules.inspect(conn,code,row,actor)) for row in body.lines]
    matches.sort(key=lambda item:(item[1]["started_at"],item[1]["ended_at"],item[0].span))
    for first,second in zip(matches,matches[1:]):
        if first[1]["ended_at"]>second[1]["started_at"]:
            raise DomainError(409,"Selected service periods overlap within the same statement")
    total=sum(item[2] for item in matches)
    conn.execute("INSERT INTO time_statements(code,member,verified_minutes,signed_by) VALUES(%s,%s,%s,%s)",
                 (body.code,code,total,actor))
    for row,_,minutes in matches:
        conn.execute("INSERT INTO statement_lines VALUES(%s,%s,%s,%s,%s)",
                     (body.code,row.span,row.estimate,minutes,row.exception_note))
    return detail(conn,body.code)


def detail(conn,code):
    row=conn.execute("SELECT * FROM time_statements WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Verified time statement not found")
    lines=conn.execute("SELECT * FROM statement_lines WHERE statement=%s ORDER BY span",(code,)).fetchall()
    return dict(row,lines=lines)
