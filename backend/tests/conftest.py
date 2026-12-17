"""Test fixtures. Tests run against a real PostgreSQL database (RLS is part of what we test).

The API connects as the non-owner ``shelfsense_app`` role, exactly like production.
"""

from __future__ import annotations

import os
import uuid

OWNER_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://shelfsense:shelfsense@localhost:5432/shelfsense_test")
APP_URL = os.environ.get("TEST_DATABASE_APP_URL", "postgresql+psycopg://shelfsense_app:shelfsense_app@localhost:5432/shelfsense_test")
os.environ.update(
    {
        "APP_ENV": "test",
        "AUTH_MODE": "local",
        "DATABASE_URL": OWNER_URL,
        "DATABASE_APP_URL": APP_URL,
        "LOCAL_JWT_SECRET": "test-secret-0123456789-abcdefghijklmnopqrstuvwxyz",
        "LLM_API_BASE": "",
        "LLM_MODEL": "",
        "MODEL_ARTIFACT_DIR": os.path.join(os.path.dirname(__file__), ".artifacts"),
        "RATE_LIMIT_ML_PER_HOUR": "100",
    }
)

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from alembic import command  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    owner = create_engine(OWNER_URL)
    with owner.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        c.execute(
            text("""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='shelfsense_app') THEN
              CREATE ROLE shelfsense_app LOGIN PASSWORD 'shelfsense_app' NOSUPERUSER NOBYPASSRLS;
            END IF; END $$;""")
        )
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    cfg.attributes["database_url"] = OWNER_URL
    command.upgrade(cfg, "head")
    yield owner
    owner.dispose()


@pytest.fixture(autouse=True)
def clean(migrated_db):
    yield
    with migrated_db.begin() as c:
        tables = [
            r[0] for r in c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'"))
        ]
        c.execute(text(f"TRUNCATE {', '.join(tables)} CASCADE"))
    limiter.reset()


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


class Api:
    def __init__(self, client: TestClient, email: str):
        self.client = client
        r = client.post("/api/v1/auth/dev-login", json={"email": email, "full_name": email.split("@")[0]})
        assert r.status_code == 200, r.text
        self.token = r.json()["access_token"]
        self.business_id: str | None = None

    def headers(self, business: bool = True) -> dict:
        h = {"Authorization": f"Bearer {self.token}"}
        if business and self.business_id:
            h["X-Business-Id"] = self.business_id
        return h

    def get(self, url: str, **kw):
        return self.client.get(url, headers=self.headers(), **kw)

    def post(self, url: str, **kw):
        return self.client.post(url, headers=self.headers(), **kw)

    def patch(self, url: str, **kw):
        return self.client.patch(url, headers=self.headers(), **kw)

    def create_business(self, name: str = "Test Hardware") -> str:
        r = self.client.post("/api/v1/auth/business", json={"name": name}, headers=self.headers(False))
        assert r.status_code == 201, r.text
        self.business_id = r.json()["id"]
        return self.business_id

    def upload(self, kind: str, filename: str, content: bytes, **form):
        return self.post("/api/v1/imports/upload", data={"kind": kind, **form}, files={"file": (filename, content, "text/csv")})


@pytest.fixture
def owner(client) -> Api:
    api = Api(client, f"owner-{uuid.uuid4().hex[:6]}@example.com")
    api.create_business()
    for code, name in (("COL", "Colombo"), ("KDY", "Kandy")):
        assert api.post("/api/v1/branches", json={"code": code, "name": name}).status_code == 201
    return api


@pytest.fixture
def outsider(client) -> Api:
    api = Api(client, f"outsider-{uuid.uuid4().hex[:6]}@example.com")
    api.create_business("Competitor Ltd")
    return api
