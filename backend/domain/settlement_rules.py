"""Prohibit overlapping service, duplicate credit, and unseen exceptions."""
from core.errors import DomainError
from domain import modeling, spans


def inspect(conn, member, row, actor):
    span=spans.get(conn,row.span)
    proof=conn.execute("SELECT * FROM beneficiary_proofs WHERE span=%s",(row.span,)).fetchone()
    if span["member"]!=member or proof is None or actor in {span["filed_by"],proof["recorded_by"]}:
        raise DomainError(409,"Current member, complete receipt and separate coordinator required")
    model=modeling.get_estimate(conn,row.estimate)
    if model["span"]!=row.span:
        raise DomainError(409,"Time estimate applies to another service span")
    measured=spans.minutes(span)
    expected=model["expected"]["expected_minutes"]
    if abs(measured-expected)>max(12,abs(expected)*.35) and not row.exception_note:
        raise DomainError(409,"Out-of-band duration requires an explicit coordinator note")
    conflict=conn.execute(
        "SELECT p.code FROM service_spans p JOIN statement_lines l ON l.span=p.code "
        "WHERE p.member=%s AND p.started_at<%s AND p.ended_at>%s LIMIT 1",
        (member,span["ended_at"],span["started_at"]),
    ).fetchone()
    if conflict:
        raise DomainError(409,"Volunteer already received credit for an overlapping window")
    return span,measured
