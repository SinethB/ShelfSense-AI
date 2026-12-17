import uuid

from sqlalchemy import text

from app.core.db import get_sessionmaker, set_tenant_context
from tests.conftest import APP_URL


def test_register_business_and_branches(owner):
    me = owner.client.get("/api/v1/auth/me", headers=owner.headers(False)).json()
    assert me["memberships"][0]["role"] == "owner"
    assert me["memberships"][0]["base_currency"] == "LKR"
    branches = owner.get("/api/v1/branches").json()
    assert [b["code"] for b in branches] == ["COL", "KDY"]
    assert owner.post("/api/v1/branches", json={"code": "COL", "name": "dup"}).status_code == 409


def test_cannot_access_other_business(owner, outsider):
    h = outsider.headers(False) | {"X-Business-Id": owner.business_id}
    for url in ("/api/v1/branches", "/api/v1/products", "/api/v1/dashboard/summary", "/api/v1/inventory"):
        assert outsider.client.get(url, headers=h).status_code == 403
    # Non-existent business looks identical (no enumeration).
    h2 = outsider.headers(False) | {"X-Business-Id": str(uuid.uuid4())}
    assert outsider.client.get("/api/v1/branches", headers=h2).status_code == 403


def test_rls_blocks_cross_tenant_reads_and_writes(owner, outsider):
    """Even a query WITHOUT a business filter only sees the scoped tenant's rows."""
    session = get_sessionmaker(APP_URL)()
    try:
        with session.begin():
            set_tenant_context(session, uuid.UUID(outsider.business_id))
            codes = session.execute(text("SELECT code FROM branches")).scalars().all()
            assert codes == []  # outsider has no branches; owner's COL/KDY are invisible
            n = session.execute(text("SELECT count(*) FROM businesses")).scalar()
            assert n == 1
        with session.begin():
            set_tenant_context(session, uuid.UUID(outsider.business_id))
            try:
                session.execute(
                    text("INSERT INTO branches (id, business_id, name, code) VALUES (gen_random_uuid(), :b, 'x', 'X')"),
                    {"b": owner.business_id},
                )
                raise AssertionError("cross-tenant insert should fail")
            except Exception as exc:
                assert "row-level security" in str(exc)
                session.rollback()
    finally:
        session.close()


def test_role_enforcement(owner, client):
    from tests.conftest import Api

    viewer = Api(client, "viewer@example.com")
    assert owner.post("/api/v1/business/members", json={"email": "viewer@example.com", "role": "viewer"}).status_code == 201
    viewer.business_id = owner.business_id
    assert viewer.get("/api/v1/branches").status_code == 200
    assert viewer.post("/api/v1/branches", json={"code": "GLE", "name": "Galle"}).status_code == 403
    assert viewer.post("/api/v1/products", json={"sku": "A-1", "name": "x"}).status_code == 403
    assert owner.post("/api/v1/business/members", json={"email": "nobody@example.com"}).status_code == 404


def test_audit_log_written(owner, migrated_db):
    with migrated_db.connect() as c:
        actions = c.execute(text("SELECT action FROM audit_logs WHERE business_id = :b"), {"b": owner.business_id}).scalars().all()
    assert "business.create" in actions and actions.count("branch.create") == 2
