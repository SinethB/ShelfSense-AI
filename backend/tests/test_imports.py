import io
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import text

PRODUCTS = """Item Code,Description,Category,UOM,Retail Price,Cost Price,Lead Time,MOQ
FT-100,Floor tile 60x60 grey,Floor Tiles,sqm,"4,500.00",3200,14,50
EL-200,LED bulb 9W,Electrical,pcs,450,300,5,20
EL-300,Switch,Electrical,pcs,-10,5,5,
,Missing sku,Electrical,pcs,100,50,5,
"""


def _sales_csv(rows):
    return (
        pd.DataFrame(rows, columns=["Invoice No", "Date", "Outlet", "Item Code", "Qty", "Rate", "Type", "UOM"]).to_csv(index=False).encode()
    )


def test_product_import_with_mapping_and_quality(owner):
    r = owner.upload("products", "products.csv", PRODUCTS.encode())
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["column_mapping"]["sku"] == "Item Code" and job["column_mapping"]["selling_price"] == "Retail Price"
    assert job["accepted_rows"] == 2 and job["rejected_rows"] == 2
    assert 0 < job["quality_score"] < 100
    detail = owner.get(f"/api/v1/imports/{job['id']}").json()
    kinds = {i["issue_type"] for i in detail["issues"]}
    assert {"invalid_price", "missing_value"} <= kinds
    products = owner.get("/api/v1/products").json()
    assert products["total"] == 2
    assert {p["sku"] for p in products["items"]} == {"FT-100", "EL-200"}


def test_sales_import_quality_checks_returns_and_idempotency(owner):
    owner.upload("products", "products.csv", PRODUCTS.encode())
    d = (date.today() - timedelta(days=3)).strftime("%d/%m/%Y")
    future = (date.today() + timedelta(days=10)).isoformat()
    rows = [
        ["INV-1", d, "COL", "FT-100", "25.5", "", "", "sqm"],
        ["INV-1", d, "COL", "EL-200", "4", "450", "", ""],
        ["INV-2", d, "COL", "EL-200", "-2", "450", "Return", ""],  # return, not deleted
        ["INV-3", future, "COL", "EL-200", "1", "450", "", ""],  # future date
        ["INV-4", d, "XXX", "EL-200", "1", "450", "", ""],  # unknown branch
        ["INV-5", d, "COL", "NOPE-1", "1", "450", "", ""],  # unknown product
        ["INV-6", d, "COL", "FT-100", "3", "4500", "", "pcs"],  # unit mismatch
        ["INV-1", d, "COL", "EL-200", "4", "450", "", ""],  # exact duplicate line
    ]
    r = owner.upload("sales", "sales.csv", _sales_csv(rows))
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["summary"] == {"invoices": 2, "lines": 3, "returns": 1}
    issues = {i["issue_type"] for i in owner.get(f"/api/v1/imports/{job['id']}").json()["issues"]}
    assert {"invalid_date", "branch_mismatch", "product_mismatch", "unit_mismatch", "duplicate_transaction", "return_transaction"} <= issues

    # Same file again -> refused; same invoices in a new file -> skipped, never double counted.
    assert owner.upload("sales", "sales.csv", _sales_csv(rows)).status_code == 409
    again = owner.upload("sales", "sales2.csv", _sales_csv(rows[:2]) + b"\n").json()
    assert again["accepted_rows"] == 0

    inv = {(i["sku"], i["branch_code"]): i["quantity"] for i in owner.get("/api/v1/inventory").json()["items"]}
    assert inv[("FT-100", "COL")] == -25.5 and inv[("EL-200", "COL")] == -2.0  # -4 sold +2 returned


def test_snapshot_opening_balance_and_reconciliation(owner, migrated_db):
    owner.upload("products", "products.csv", PRODUCTS.encode())
    d0 = (date.today() - timedelta(days=10)).isoformat()
    snap = f"Count Date,Branch,SKU,On Hand\n{d0},COL,EL-200,100\n".encode()
    assert owner.upload("inventory_snapshots", "s1.csv", snap).json()["summary"]["opening_balances"] == 1
    d1 = (date.today() - timedelta(days=5)).isoformat()
    owner.upload("sales", "s.csv", _sales_csv([["A1", d1, "COL", "EL-200", "10", "450", "", ""]]))
    d2 = (date.today() - timedelta(days=2)).isoformat()
    r = owner.upload(
        "inventory_snapshots", "s2.csv", f"date,branch,sku,qty\n{d2},COL,EL-200,85\n".encode(), apply_corrections="true"
    ).json()
    assert r["summary"] == {"opening_balances": 0, "reconciled": 0, "mismatched": 1, "corrections": 1}
    bal = owner.get("/api/v1/inventory").json()["items"][0]
    assert bal["quantity"] == 85.0  # ledger now reconciles with the physical count
    with migrated_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM inventory_events WHERE event_type='correction'")).scalar() == 1


def test_xlsx_upload_and_file_validation(owner):
    buf = io.BytesIO()
    pd.read_csv(io.StringIO(PRODUCTS)).to_excel(buf, index=False)
    r = owner.post(
        "/api/v1/imports/upload",
        data={"kind": "products"},
        files={"file": ("p.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r.status_code == 201 and r.json()["accepted_rows"] == 2
    bad = owner.post("/api/v1/imports/upload", data={"kind": "products"}, files={"file": ("evil.exe", b"MZ\x90\x00", "text/csv")})
    assert bad.status_code == 400
    fake = owner.post("/api/v1/imports/upload", data={"kind": "products"}, files={"file": ("x.xlsx", b"not a zip", "text/csv")})
    assert fake.status_code == 400
    missing = owner.post("/api/v1/imports/upload", data={"kind": "sales"}, files={"file": ("x.csv", b"foo,bar\n1,2\n", "text/csv")})
    assert missing.status_code == 400 and "required columns" in missing.json()["error"]["message"]


def test_preview_does_not_write(owner):
    r = owner.post("/api/v1/imports/preview", data={"kind": "products"}, files={"file": ("p.csv", PRODUCTS.encode(), "text/csv")})
    assert r.status_code == 200 and r.json()["row_count"] == 4
    assert owner.get("/api/v1/products").json()["total"] == 0


def test_formula_injection_neutralised(owner):
    csv = b'sku,name,unit\nX-1,=HYPERLINK("http://evil"),pcs\n'
    owner.upload("products", "p.csv", csv)
    assert owner.get("/api/v1/products").json()["items"][0]["name"].startswith("'=")
