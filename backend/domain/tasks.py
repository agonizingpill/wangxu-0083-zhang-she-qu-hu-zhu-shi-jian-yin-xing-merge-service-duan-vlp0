"""Queue entry point for robust service duration fitting."""
from core.errors import DomainError
from domain.duration import estimate


def run(conn,kind,payload):
    if kind=="duration_fit":
        return estimate(conn,payload["span"])
    raise DomainError(422,"Unexpected time-bank modeling job")
