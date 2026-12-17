import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def _setup(owner):
    owner.upload("products", "p.csv", b"sku,name,unit,cost\nEL-1,Bulb,pcs,100\n")
    pid = owner.get("/api/v1/products").json()["items"][0]["id"]
    br = {b["code"]: b["id"] for b in owner.get("/api/v1/branches").json()}
    return pid, br


def test_adjustment_transfer_and_ledger_balance(owner, migrated_db):
    pid, br = _setup(owner)
    r = owner.post(
        "/api/v1/inventory/adjustments", json={"branch_id": br["COL"], "product_id": pid, "quantity_delta": "50", "reason": "Initial count"}
    )
    assert r.status_code == 201
    assert (
        owner.post(
            "/api/v1/inventory/transfers",
            json={"from_branch_id": br["COL"], "to_branch_id": br["KDY"], "product_id": pid, "quantity": "80"},
        ).status_code
        == 400
    )
    assert (
        owner.post(
            "/api/v1/inventory/transfers",
            json={"from_branch_id": br["COL"], "to_branch_id": br["KDY"], "product_id": pid, "quantity": "20"},
        ).status_code
        == 201
    )
    bal = {i["branch_code"]: i for i in owner.get("/api/v1/inventory").json()["items"]}
    assert bal["COL"]["quantity"] == 30 and bal["KDY"]["quantity"] == 20
    assert bal["COL"]["stock_value"] == 3000
    with migrated_db.connect() as c:
        ledger = c.execute(text("SELECT branch_id::text, sum(quantity_delta) FROM inventory_events GROUP BY 1")).all()
        assert {b: float(q) for b, q in ledger} == {br["COL"]: 30.0, br["KDY"]: 20.0}
        assert c.execute(text("SELECT count(*) FROM audit_logs WHERE action LIKE 'inventory.%'")).scalar() == 2


def test_ledger_is_append_only(owner, migrated_db):
    pid, br = _setup(owner)
    owner.post("/api/v1/inventory/adjustments", json={"branch_id": br["COL"], "product_id": pid, "quantity_delta": "5", "reason": "count"})
    with pytest.raises(DBAPIError, match="append-only"), migrated_db.begin() as c:
        c.execute(text("UPDATE inventory_events SET quantity_delta = 500"))


def test_cross_tenant_product_reference_rejected(owner, outsider):
    pid, _ = _setup(owner)
    outsider.post("/api/v1/branches", json={"code": "X1", "name": "x"})
    obr = outsider.get("/api/v1/branches").json()[0]["id"]
    r = outsider.post("/api/v1/inventory/adjustments", json={"branch_id": obr, "product_id": pid, "quantity_delta": "5", "reason": "steal"})
    assert r.status_code == 404


def test_audit_log_is_append_only(owner, migrated_db):
    with migrated_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_logs")).scalar_one() > 0  # business + branches were audited
        assert not c.execute(text("SELECT has_table_privilege('shelfsense_app', 'audit_logs', 'DELETE')")).scalar_one()
    for stmt in ("UPDATE audit_logs SET action = 'edited'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"), migrated_db.begin() as c:
            c.execute(text(stmt))
