"""Integration test setup: a dedicated QueryLens database, a small demo shop target, Redis db 14."""

import os

from cryptography.fernet import Fernet

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/queryline_test")
TEST_TARGET_URL = os.environ.get("TEST_TARGET_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/shop_test")
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/14")

# Must be set before any app module reads settings.
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=TEST_DATABASE_URL,
    REDIS_URL=TEST_REDIS_URL,
    JWT_SECRET="test-secret-test-secret-test-secret-123",
    ENCRYPTION_KEY=Fernet.generate_key().decode(),
    DEMO_TARGET_DATABASE_URL=TEST_TARGET_URL,
    RATE_LIMIT_PER_MINUTE="10000",
    ANALYZE_RATE_LIMIT_PER_MINUTE="10000",
)

from collections.abc import Iterator  # noqa: E402

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.core.db import get_engine, sqlalchemy_url  # noqa: E402
from app.core.ratelimit import get_redis  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import seed_shop  # noqa: E402

HERE = os.path.dirname(__file__)


@pytest.fixture(scope="session", autouse=True)
def databases() -> None:
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    cfg = Config(os.path.join(HERE, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "..", "alembic"))
    cfg.set_main_option("sqlalchemy.url", sqlalchemy_url(TEST_DATABASE_URL))
    command.upgrade(cfg, "head")
    seed_shop(TEST_TARGET_URL, scale=0.1)


@pytest.fixture(autouse=True)
def clean_state() -> Iterator[None]:
    with get_engine().begin() as c:
        c.execute(text("TRUNCATE analyses, slow_queries, slow_logs, connections, users CASCADE"))
    get_redis().flushdb()
    yield


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


def register(client: TestClient, email: str, password: str = "Passw0rd!") -> dict[str, str]:
    res = client.post("/api/auth/register", json={"email": email, "name": email.split("@")[0], "password": password})
    assert res.status_code == 201, res.text
    body = res.json()
    return {"token": body["token"], "id": body["user"]["id"], "role": body["user"]["role"]}


def auth(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def promote(client: TestClient, admin_token: str, user_id: str, role: str) -> None:
    res = client.patch(f"/api/users/{user_id}/role", json={"role": role}, headers=auth(admin_token))
    assert res.status_code == 200, res.text


def shop_indexes() -> set[str]:
    with psycopg.connect(TEST_TARGET_URL) as conn:
        return {r[0] for r in conn.execute("select indexname from pg_indexes where schemaname = 'public'").fetchall()}
