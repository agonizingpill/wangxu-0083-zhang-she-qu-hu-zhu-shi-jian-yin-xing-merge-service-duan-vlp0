import os

os.environ.setdefault("DATABASE_URL", "postgresql://wangxu@127.0.0.1:18162/wangxu")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:16379/0")
os.environ.setdefault("PROJECT_ID", "wangxu-0083")
os.environ.setdefault("JWT_SECRET", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("SEED_DEMO", "false")

import pytest
from psycopg.types.json import Jsonb

from core.bootstrap import migrate
from core.db import transaction
from core.passwords import encode_password


@pytest.fixture(scope="session")
def app():
    from fastapi.testclient import TestClient

    migrate()
    from main import app as fastapi_app

    with TestClient(fastapi_app) as client:
        yield client


def _reset_database(conn):
    # Serialize resets across tests; the lock releases at transaction end.
    conn.execute("SELECT pg_advisory_xact_lock(884399)")
    conn.execute("TRUNCATE model_reviews, duration_estimates, statement_lines, time_statements, "
                 "beneficiary_proofs, service_spans, duration_models, reference_spans, "
                 "members, jobs, audit_events, users RESTART IDENTITY CASCADE")


@pytest.fixture()
def clean_db():
    """Reset all business tables; commits before handing out a fresh connection."""
    with transaction() as conn:
        _reset_database(conn)
    with transaction() as conn:
        yield conn


@pytest.fixture()
def seeded():
    """Reference corpus, bootstrapped models and login accounts, all committed."""
    from domain.seed import seed

    with transaction() as conn:
        _reset_database(conn)
    with transaction() as conn:
        seed(conn)
        conn.execute(
            "INSERT INTO users(username,password,role) VALUES(%s,%s,'admin'),(%s,%s,'operator'),(%s,%s,'viewer')",
            ("admin", encode_password("admin-pw"), "op", encode_password("op-pw"),
             "view", encode_password("view-pw")),
        )
    with transaction() as conn:
        yield conn


def token(client, username, password):
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return f"Bearer {resp.json()['access_token']}"


@pytest.fixture()
def auth(app):
    return {
        "admin": token(app, "admin", "admin-pw"),
        "operator": token(app, "op", "op-pw"),
        "viewer": token(app, "view", "view-pw"),
    }


@pytest.fixture()
def run_jobs():
    """Drain queued jobs in-process, mirroring core.queue_worker.perform_one."""
    from domain.tasks import run
    from core.errors import DomainError

    def _drain(conn, limit=20):
        processed = []
        for _ in range(limit):
            job = conn.execute(
                "SELECT id, kind, payload FROM jobs WHERE status='queued' "
                "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
            ).fetchone()
            if job is None:
                break
            try:
                with conn.transaction():
                    result = Jsonb(run(conn, job["kind"], job["payload"]))
                    conn.execute(
                        "UPDATE jobs SET status='succeeded', result=%s, completed_at=now() WHERE id=%s",
                        (result, job["id"]),
                    )
                    processed.append((job["id"], "succeeded"))
            except DomainError as exc:
                conn.execute(
                    "UPDATE jobs SET status='failed', error=%s, completed_at=now() WHERE id=%s",
                    (exc.detail, job["id"]),
                )
                processed.append((job["id"], f"failed: {exc.detail}"))
        return processed

    return _drain
