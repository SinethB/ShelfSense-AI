import time
import uuid

import jwt
import pytest
from sqlalchemy import create_engine, text

from app.core.config import Settings, get_settings
from app.core.security import AuthError, issue_local_token, verify_token
from tests.conftest import APP_URL


def test_local_token_roundtrip():
    token, ttl = issue_local_token("Owner@Example.com")
    p = verify_token(token)
    assert p.email == "owner@example.com" and ttl > 0


@pytest.mark.parametrize(
    "mutate",
    [
        {"aud": "anon"},
        {"exp": int(time.time()) - 10},
        {"iss": "someone-else"},
    ],
)
def test_rejects_bad_claims(mutate):
    s = get_settings()
    claims = {"sub": str(uuid.uuid4()), "aud": "authenticated", "iss": "shelfsense-local", "exp": int(time.time()) + 60, **mutate}
    with pytest.raises(AuthError):
        verify_token(jwt.encode(claims, s.local_jwt_secret, algorithm="HS256"))


def test_rejects_wrong_signature_and_alg_none():
    claims = {"sub": str(uuid.uuid4()), "aud": "authenticated", "iss": "shelfsense-local", "exp": int(time.time()) + 60}
    with pytest.raises(AuthError):
        verify_token(jwt.encode(claims, "x" * 40, algorithm="HS256"))
    with pytest.raises(AuthError):
        verify_token(jwt.encode(claims, None, algorithm="none"))


def test_production_refuses_insecure_config():
    with pytest.raises(ValueError):
        Settings(app_env="production", auth_mode="local")
    with pytest.raises(ValueError):
        Settings(app_env="production", auth_mode="supabase", supabase_url="https://x.supabase.co", database_app_url=None)


def test_requires_authentication(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "X-Request-Id" in r.headers


def test_runtime_role_cannot_bypass_rls():
    eng = create_engine(APP_URL)
    with eng.connect() as c:
        row = c.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert row == (False, False)


def test_every_tenant_table_has_rls(migrated_db):
    with migrated_db.connect() as c:
        missing = (
            c.execute(
                text("""
            SELECT c.relname FROM pg_class c JOIN information_schema.columns col
              ON col.table_name = c.relname AND col.column_name = 'business_id'
            WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
              AND NOT (c.relrowsecurity AND c.relforcerowsecurity)""")
            )
            .scalars()
            .all()
        )
    assert missing == []
