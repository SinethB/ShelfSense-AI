"""CSV/Excel ETL: validate -> map columns -> transform -> data-quality checks -> load.

Design notes
* Every rejected or suspicious row produces a ``DataQualityIssue`` the user can review.
* Loads are idempotent: a file with the same SHA-256 is refused, and invoices / purchase
  orders already in the database are skipped (never double-counted).
* Negative sales quantities are *not* deleted: they are booked as returns.
* Sales, receipts and opening balances are posted to the immutable inventory ledger.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.api.deps import Tenant
from app.core.errors import Conflict, DomainError
from app.models import (
    Branch,
    DataQualityIssue,
    ImportJob,
    InventoryEvent,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    Sale,
    SaleItem,
    StockSnapshot,
    Supplier,
)
from app.pipelines.ingestion.mapping import SCHEMAS, auto_map, missing_required
from app.pipelines.transformation import parsers as P
from app.services.catalog import get_or_create_category
from app.services.tenancy import audit

SEVERITY_WEIGHT = {"error": 1.0, "warning": 0.25, "info": 0.0}
MAX_STORED_ISSUES = 2000


@dataclass
class Issues:
    rows: list[dict[str, Any]] = field(default_factory=list)
    rejected: set[int] = field(default_factory=set)

    def add_mask(
        self, df: pd.DataFrame, mask: pd.Series, fld: str | None, kind: str, severity: str, msg: str, raw_col: str | None = None
    ) -> None:
        mask = mask.fillna(False).astype(bool)
        if not mask.any():
            return
        for idx in df.index[mask]:
            raw = df.at[idx, raw_col] if raw_col and raw_col in df.columns else None
            self.rows.append(
                {
                    "row_number": int(idx) + 2,
                    "field": fld,
                    "issue_type": kind,
                    "severity": severity,
                    "message": msg,
                    "raw_value": None if raw is None else str(raw)[:500],
                }
            )
            if severity == "error":
                self.rejected.add(int(idx))

    def score(self, total: int) -> float:
        if total == 0:
            return 0.0
        penalty = sum(SEVERITY_WEIGHT[i["severity"]] for i in self.rows)
        return round(max(0.0, 100.0 * (1 - penalty / total)), 1)


@dataclass
class Prepared:
    kind: str
    mapping: dict[str, str | None]
    frame: pd.DataFrame  # canonical, parsed
    raw: pd.DataFrame
    issues: Issues
    lookups: dict[str, dict[str, Any]]

    @property
    def accepted(self) -> pd.DataFrame:
        return self.frame.drop(index=list(self.issues.rejected), errors="ignore")


# --------------------------------------------------------------------------------------------
# Transform (pure, no database)
# --------------------------------------------------------------------------------------------
def _canonical(kind: str, raw: pd.DataFrame, mapping: dict[str, str | None]) -> pd.DataFrame:
    out = pd.DataFrame(index=raw.index)
    for spec in SCHEMAS[kind]:
        col = mapping.get(spec.name)
        out[spec.name] = raw[col] if col else ""
    return out


def _required_missing(df: pd.DataFrame, issues: Issues, fields: list[str]) -> None:
    for f in fields:
        issues.add_mask(df, df[f].astype(str).str.strip() == "", f, "missing_value", "error", f"Missing required value '{f}'")


def transform(kind: str, raw: pd.DataFrame, mapping: dict[str, str | None]) -> tuple[pd.DataFrame, Issues]:
    issues = Issues()
    df = _canonical(kind, raw, mapping)
    required = [s.name for s in SCHEMAS[kind] if s.required]
    _required_missing(df, issues, required)
    now = pd.Timestamp.now(tz=None) + pd.Timedelta(days=1)

    def num(col: str, *, positive: bool = False, allow_negative: bool = False) -> None:
        if col not in df:
            return
        orig = df[col].copy()
        df[col] = P.parse_number(orig)
        present = orig.astype(str).str.strip() != ""
        issues.add_mask(df.assign(_raw=orig), present & df[col].isna(), col, "invalid_number", "error", f"'{col}' is not a number", "_raw")
        if positive:
            issues.add_mask(df.assign(_raw=orig), df[col] <= 0, col, "invalid_value", "error", f"'{col}' must be greater than zero", "_raw")
        elif not allow_negative:
            issues.add_mask(
                df.assign(_raw=orig),
                df[col] < 0,
                col,
                "invalid_price" if "price" in col or "cost" in col else "invalid_value",
                "error",
                f"'{col}' cannot be negative",
                "_raw",
            )

    def dt(col: str, required: bool) -> None:
        orig = df[col].copy()
        df[col] = P.parse_date(orig)
        present = orig.astype(str).str.strip() != ""
        issues.add_mask(
            df.assign(_raw=orig), present & df[col].isna(), col, "invalid_date", "error", f"'{col}' is not a valid date", "_raw"
        )
        issues.add_mask(df.assign(_raw=orig), df[col] > now, col, "invalid_date", "error", "Date is in the future", "_raw")
        if not required:
            return

    if "sku" in df:
        df["sku"] = P.normalise_code(df["sku"])
    for c in ("branch_code", "supplier_code", "code"):
        if c in df:
            df[c] = P.normalise_code(df[c])
    for c in (
        "name",
        "category",
        "brand",
        "customer_reference",
        "invoice_number",
        "po_number",
        "contact_email",
        "phone",
        "size",
        "colour",
        "grade",
    ):
        if c in df:
            df[c] = P.clean_str(df[c])
    if "unit" in df:
        df["unit"] = P.normalise_unit(df["unit"])

    if kind == "products":
        for c in ("selling_price", "unit_cost", "minimum_order_qty"):
            num(c)
        num("lead_time_days")
        num("pack_size")
        issues.add_mask(df, df["pack_size"] == 0, "pack_size", "invalid_value", "error", "Pack size must be greater than zero")
        dup = df["sku"].duplicated(keep="last") & (df["sku"] != "")
        issues.add_mask(df, dup, "sku", "duplicate_row", "warning", "SKU appears more than once; the last row is used", "sku")
        df.loc[dup, "_skip"] = True
    elif kind == "suppliers":
        num("lead_time_days")
        num("lead_time_std_days")
        dup = df["code"].duplicated(keep="last")
        issues.add_mask(df, dup, "code", "duplicate_row", "warning", "Supplier code repeated; last row is used", "code")
        df.loc[dup, "_skip"] = True
    elif kind == "sales":
        dt("date", True)
        num("quantity", allow_negative=True)
        issues.add_mask(df, df["quantity"] == 0, "quantity", "invalid_value", "error", "Quantity cannot be zero")
        for c in ("unit_price", "discount"):
            num(c)
        num("net_value", allow_negative=True)
        ttype = df["transaction_type"].astype(str).str.lower()
        is_return_type = ttype.str.contains("return|refund|credit", regex=True)
        df["is_return"] = (df["quantity"] < 0) | is_return_type
        df["quantity"] = df["quantity"].abs()
        issues.add_mask(
            df,
            df["is_return"] & ~df.index.isin(list(issues.rejected)),
            "quantity",
            "return_transaction",
            "info",
            "Booked as a customer return (not deleted)",
        )
        key_cols = ["invoice_number", "branch_code", "sku", "quantity", "date", "is_return"]
        dup = df.duplicated(subset=key_cols, keep="first")
        issues.add_mask(df, dup, None, "duplicate_transaction", "error", "Exact duplicate line within the file", "invoice_number")
    elif kind == "inventory_snapshots":
        dt("date", True)
        num("quantity", allow_negative=True)
        issues.add_mask(df, df["quantity"] < 0, "quantity", "negative_stock", "warning", "Negative stock count; please verify")
        dup = df.duplicated(subset=["date", "branch_code", "sku"], keep="last")
        issues.add_mask(df, dup, None, "duplicate_row", "warning", "Repeated count for the same day; last row is used", "sku")
        df.loc[dup, "_skip"] = True
    elif kind == "purchases":
        dt("order_date", True)
        for c in ("expected_date", "received_date"):
            orig = df[c].copy()
            df[c] = P.parse_date(orig)
            issues.add_mask(
                df.assign(_raw=orig),
                (orig.astype(str).str.strip() != "") & df[c].isna(),
                c,
                "invalid_date",
                "error",
                f"'{c}' is not a valid date",
                "_raw",
            )
        num("quantity", positive=True)
        num("unit_cost")
        num("received_quantity")
    if "_skip" not in df:
        df["_skip"] = False
    df["_skip"] = df["_skip"].fillna(False).astype(bool)
    return df, issues


# --------------------------------------------------------------------------------------------
# Context checks (read-only database lookups)
# --------------------------------------------------------------------------------------------
def _lookup(db: Session, model: Any, key: str, business_id: uuid.UUID, values: set[str]) -> dict[str, Any]:
    if not values:
        return {}
    col = getattr(model, key)
    rows = db.execute(select(col, model).where(model.business_id == business_id, col.in_(list(values)))).all()
    return {k: v for k, v in rows}


def context_checks(db: Session, tenant: Tenant, prep_df: pd.DataFrame, kind: str, issues: Issues) -> dict[str, dict[str, Any]]:
    bid = tenant.business_id
    lookups: dict[str, dict[str, Any]] = {}
    df = prep_df
    if "branch_code" in df:
        lookups["branch"] = _lookup(db, Branch, "code", bid, set(df["branch_code"]) - {""})
        unknown = (df["branch_code"] != "") & ~df["branch_code"].isin(lookups["branch"].keys())
        issues.add_mask(
            df, unknown, "branch_code", "branch_mismatch", "error", "Unknown branch code; create the branch first", "branch_code"
        )
    if "sku" in df and kind != "products":
        lookups["product"] = _lookup(db, Product, "sku", bid, set(df["sku"]) - {""})
        unknown = (df["sku"] != "") & ~df["sku"].isin(lookups["product"].keys())
        issues.add_mask(df, unknown, "sku", "product_mismatch", "error", "SKU not found in the product master", "sku")
        if kind == "sales" and "unit" in df:
            prod_unit = df["sku"].map(
                lambda s: (
                    P.UNIT_ALIASES.get((lookups["product"][s].unit or "").lower(), (lookups["product"][s].unit or "").lower())
                    if s in lookups["product"]
                    else ""
                )
            )
            mismatch = (df["unit"] != "") & (prod_unit != "") & (df["unit"] != prod_unit)
            issues.add_mask(
                df.assign(_u=df["unit"] + " vs " + prod_unit),
                mismatch,
                "unit",
                "unit_mismatch",
                "error",
                "Unit differs from the product master unit",
                "_u",
            )
    if "supplier_code" in df:
        lookups["supplier"] = _lookup(db, Supplier, "code", bid, set(df["supplier_code"]) - {""})
        unknown = (df["supplier_code"] != "") & ~df["supplier_code"].isin(lookups["supplier"].keys())
        issues.add_mask(
            df, unknown, "supplier_code", "supplier_mismatch", "warning", "Unknown supplier code; it will be ignored", "supplier_code"
        )
    if kind == "sales":
        invs = set(df["invoice_number"]) - {""}
        existing = set()
        if invs:
            existing = {
                (b, i)
                for b, i in db.execute(
                    select(Sale.branch_id, Sale.invoice_number).where(Sale.business_id == bid, Sale.invoice_number.in_(list(invs)))
                ).all()
            }
        branch_ids = df["branch_code"].map(lambda c: lookups["branch"][c].id if c in lookups.get("branch", {}) else None)
        dup = pd.Series([(b, i) in existing for b, i in zip(branch_ids, df["invoice_number"], strict=True)], index=df.index)
        issues.add_mask(df, dup, "invoice_number", "duplicate_transaction", "error", "Invoice already imported; skipped", "invoice_number")
    if kind == "purchases":
        pos = set(df["po_number"]) - {""}
        existing_po = (
            set(db.scalars(select(PurchaseOrder.po_number).where(PurchaseOrder.business_id == bid, PurchaseOrder.po_number.in_(list(pos)))))
            if pos
            else set()
        )
        issues.add_mask(
            df,
            df["po_number"].isin(existing_po),
            "po_number",
            "duplicate_transaction",
            "error",
            "Purchase order already imported; skipped",
            "po_number",
        )
    return lookups


def prepare(db: Session, tenant: Tenant, kind: str, raw: pd.DataFrame, override: dict[str, str] | None) -> Prepared:
    if kind not in SCHEMAS:
        raise DomainError("Unknown import type")
    mapping = auto_map(kind, list(raw.columns), override)
    missing = missing_required(kind, mapping)
    if missing:
        raise DomainError(
            f"Could not find required columns: {', '.join(missing)}. Provide a column mapping.",
            code="missing_columns",
        )
    df, issues = transform(kind, raw, mapping)
    lookups = context_checks(db, tenant, df, kind, issues)
    return Prepared(kind, mapping, df, raw, issues, lookups)


# --------------------------------------------------------------------------------------------
# Load
# --------------------------------------------------------------------------------------------
def _dec(v: Any, places: str = "0.01") -> Decimal | None:
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA:
        return None
    return Decimal(str(v)).quantize(Decimal(places))


def _ts(v: pd.Timestamp) -> datetime:
    ts = pd.Timestamp(v)
    if ts.tzinfo is None:
        # Business-local date; store at noon UTC so the calendar day is stable in Asia/Colombo.
        ts = ts.normalize() + pd.Timedelta(hours=12) if ts == ts.normalize() else ts
        ts = ts.tz_localize(UTC)
    return ts.to_pydatetime()


def _load_products(db: Session, tenant: Tenant, p: Prepared) -> dict[str, int]:
    df = p.accepted[~p.accepted["_skip"]]
    existing = _lookup(db, Product, "sku", tenant.business_id, set(df["sku"]))
    suppliers = _lookup(db, Supplier, "code", tenant.business_id, set(df["supplier_code"]) - {""})
    created = updated = 0
    for r in df.itertuples(index=False):
        attrs = {k: getattr(r, k) for k in ("size", "colour", "grade") if getattr(r, k)}
        values = {
            "name": r.name,
            "brand": r.brand or None,
            "unit": r.unit or "pcs",
            "attributes": attrs or None,
            "selling_price": _dec(r.selling_price),
            "unit_cost": _dec(r.unit_cost),
            "lead_time_days": None if pd.isna(r.lead_time_days) else int(r.lead_time_days),
            "minimum_order_qty": _dec(r.minimum_order_qty, "0.001"),
            "pack_size": _dec(r.pack_size, "0.001"),
            "category_id": get_or_create_category(db, tenant.business_id, r.category or None),
            "primary_supplier_id": suppliers[r.supplier_code].id if r.supplier_code in suppliers else None,
        }
        prod = existing.get(r.sku)
        if prod:
            for k, v in values.items():
                if v is not None:
                    setattr(prod, k, v)
            updated += 1
        else:
            db.add(Product(business_id=tenant.business_id, sku=r.sku, **values))
            created += 1
    return {"created": created, "updated": updated}


def _load_suppliers(db: Session, tenant: Tenant, p: Prepared) -> dict[str, int]:
    df = p.accepted[~p.accepted["_skip"]]
    existing = _lookup(db, Supplier, "code", tenant.business_id, set(df["code"]))
    created = updated = 0
    for r in df.itertuples(index=False):
        values = {
            "name": r.name,
            "contact_email": r.contact_email or None,
            "phone": r.phone or None,
            "default_lead_time_days": None if pd.isna(r.lead_time_days) else int(r.lead_time_days),
            "lead_time_std_days": _dec(r.lead_time_std_days),
        }
        s = existing.get(r.code)
        if s:
            for k, v in values.items():
                if v is not None:
                    setattr(s, k, v)
            updated += 1
        else:
            db.add(Supplier(business_id=tenant.business_id, code=r.code, **values))
            created += 1
    return {"created": created, "updated": updated}


def _load_sales(db: Session, tenant: Tenant, p: Prepared, job_id: uuid.UUID) -> dict[str, int]:
    df = p.accepted.copy()
    if df.empty:
        return {"invoices": 0, "lines": 0, "returns": 0}
    bid = tenant.business_id
    df["branch_id"] = df["branch_code"].map(lambda c: p.lookups["branch"][c].id)
    df["product"] = df["sku"].map(lambda s: p.lookups["product"][s])
    df["unit_price"] = df["unit_price"].where(
        df["unit_price"].notna(), df["product"].map(lambda x: float(x.selling_price) if x.selling_price is not None else np.nan)
    )
    df["discount"] = df["discount"].fillna(0.0)
    sign = np.where(df["is_return"], -1.0, 1.0)
    computed = df["quantity"] * df["unit_price"].fillna(0) - df["discount"]
    df["net_value"] = np.where(df["net_value"].notna(), df["net_value"].abs() * sign, computed * sign)

    sales_rows, item_rows, event_rows = [], [], []
    for (branch_id, invoice), g in df.groupby(["branch_id", "invoice_number"], sort=False):
        sale_id = uuid.uuid4()
        tx_date = _ts(g["date"].iloc[0])
        sales_rows.append(
            {
                "id": sale_id,
                "business_id": bid,
                "branch_id": branch_id,
                "invoice_number": invoice,
                "transaction_date": tx_date,
                "customer_reference": (g["customer_reference"].iloc[0] or None),
                "total_value": _dec(float(g["net_value"].sum())),
                "import_job_id": job_id,
            }
        )
        for r in g.itertuples(index=False):
            qty = Decimal(str(r.quantity)).quantize(Decimal("0.001"))
            signed = -qty if r.is_return else qty
            item_rows.append(
                {
                    "id": uuid.uuid4(),
                    "business_id": bid,
                    "sale_id": sale_id,
                    "product_id": r.product.id,
                    "quantity": signed,
                    "unit_price": _dec(r.unit_price),
                    "discount_value": _dec(r.discount) or Decimal(0),
                    "net_value": _dec(r.net_value),
                }
            )
            event_rows.append(
                {
                    "id": uuid.uuid4(),
                    "business_id": bid,
                    "branch_id": branch_id,
                    "product_id": r.product.id,
                    "event_type": "return" if r.is_return else "sale",
                    "quantity_delta": qty if r.is_return else -qty,
                    "unit_cost": r.product.unit_cost,
                    "reference_type": "sale",
                    "reference_id": sale_id,
                    "occurred_at": tx_date,
                }
            )
    db.execute(insert(Sale), sales_rows)
    db.execute(insert(SaleItem), item_rows)
    db.execute(insert(InventoryEvent), event_rows)
    return {"invoices": len(sales_rows), "lines": len(item_rows), "returns": int(df["is_return"].sum())}


def _ledger_balance(db: Session, bid: uuid.UUID, branch_id: uuid.UUID, product_id: uuid.UUID, until: datetime) -> tuple[float, int]:
    row = db.execute(
        select(func.coalesce(func.sum(InventoryEvent.quantity_delta), 0), func.count(InventoryEvent.id)).where(
            InventoryEvent.business_id == bid,
            InventoryEvent.branch_id == branch_id,
            InventoryEvent.product_id == product_id,
            InventoryEvent.occurred_at <= until,
        )
    ).one()
    return float(row[0]), int(row[1])


def _load_snapshots(db: Session, tenant: Tenant, p: Prepared, job_id: uuid.UUID, apply_corrections: bool) -> dict[str, int]:
    df = p.accepted[~p.accepted["_skip"]]
    bid = tenant.business_id
    opened = reconciled = mismatched = corrected = 0
    for r in df.itertuples(index=False):
        branch = p.lookups["branch"][r.branch_code]
        product = p.lookups["product"][r.sku]
        day_end = _ts(pd.Timestamp(r.date).normalize()) + timedelta(hours=11, minutes=59)
        ledger_qty, n_events = _ledger_balance(db, bid, branch.id, product.id, day_end)
        counted = Decimal(str(r.quantity)).quantize(Decimal("0.001"))
        snap_values = {"quantity": counted, "ledger_quantity": Decimal(str(ledger_qty)).quantize(Decimal("0.001")), "import_job_id": job_id}
        snap = db.scalar(
            select(StockSnapshot).where(
                StockSnapshot.business_id == bid,
                StockSnapshot.branch_id == branch.id,
                StockSnapshot.product_id == product.id,
                StockSnapshot.snapshot_date == pd.Timestamp(r.date).date(),
            )
        )
        if snap:
            for k, v in snap_values.items():
                setattr(snap, k, v)
        else:
            db.add(
                StockSnapshot(
                    business_id=bid, branch_id=branch.id, product_id=product.id, snapshot_date=pd.Timestamp(r.date).date(), **snap_values
                )
            )
        if n_events == 0:
            db.add(
                InventoryEvent(
                    business_id=bid,
                    branch_id=branch.id,
                    product_id=product.id,
                    event_type="opening_balance",
                    quantity_delta=counted,
                    unit_cost=product.unit_cost,
                    reference_type="import",
                    reference_id=job_id,
                    note="Opening balance from stock count",
                    created_by=tenant.user_id,
                    occurred_at=day_end,
                )
            )
            opened += 1
            continue
        diff = float(counted) - ledger_qty
        if abs(diff) < 1e-6:
            reconciled += 1
            continue
        mismatched += 1
        p.issues.rows.append(
            {
                "row_number": None,
                "field": "quantity",
                "issue_type": "stock_reconciliation",
                "severity": "warning",
                "message": f"{r.sku} @ {r.branch_code}: counted {float(counted):g}, ledger {ledger_qty:g} (diff {diff:+g})"
                + ("; correction posted" if apply_corrections else ""),
                "raw_value": None,
            }
        )
        if apply_corrections:
            db.add(
                InventoryEvent(
                    business_id=bid,
                    branch_id=branch.id,
                    product_id=product.id,
                    event_type="correction",
                    quantity_delta=Decimal(str(diff)).quantize(Decimal("0.001")),
                    unit_cost=product.unit_cost,
                    reference_type="stock_count",
                    reference_id=job_id,
                    note="Stock count reconciliation",
                    created_by=tenant.user_id,
                    occurred_at=day_end,
                )
            )
            corrected += 1
    return {"opening_balances": opened, "reconciled": reconciled, "mismatched": mismatched, "corrections": corrected}


def _load_purchases(db: Session, tenant: Tenant, p: Prepared) -> dict[str, int]:
    df = p.accepted
    bid = tenant.business_id
    pos = items = receipts = 0
    for (po_number, branch_code), g in df.groupby(["po_number", "branch_code"], sort=False):
        first = g.iloc[0]
        branch = p.lookups["branch"][branch_code]
        supplier = p.lookups.get("supplier", {}).get(first["supplier_code"])
        received = pd.notna(first["received_date"])
        po = PurchaseOrder(
            business_id=bid,
            branch_id=branch.id,
            supplier_id=supplier.id if supplier else None,
            po_number=po_number,
            status="received" if received else "confirmed",
            order_date=pd.Timestamp(first["order_date"]).date(),
            expected_date=pd.Timestamp(first["expected_date"]).date() if pd.notna(first["expected_date"]) else None,
            received_date=pd.Timestamp(first["received_date"]).date() if received else None,
        )
        db.add(po)
        db.flush()
        pos += 1
        for r in g.itertuples(index=False):
            product = p.lookups["product"][r.sku]
            rq = r.received_quantity if pd.notna(r.received_quantity) else (r.quantity if received else 0)
            db.add(
                PurchaseOrderItem(
                    business_id=bid,
                    purchase_order_id=po.id,
                    product_id=product.id,
                    quantity=_dec(r.quantity, "0.001"),
                    received_quantity=_dec(rq, "0.001") or Decimal(0),
                    unit_cost=_dec(r.unit_cost) or product.unit_cost,
                )
            )
            items += 1
            if received and rq and rq > 0:
                db.add(
                    InventoryEvent(
                        business_id=bid,
                        branch_id=branch.id,
                        product_id=product.id,
                        event_type="purchase_receipt",
                        quantity_delta=_dec(rq, "0.001"),
                        unit_cost=_dec(r.unit_cost) or product.unit_cost,
                        reference_type="purchase_order",
                        reference_id=po.id,
                        occurred_at=_ts(r.received_date),
                    )
                )
                receipts += 1
    return {"purchase_orders": pos, "lines": items, "receipts": receipts}


def run_import(
    db: Session,
    tenant: Tenant,
    *,
    kind: str,
    filename: str,
    sha256: str,
    raw: pd.DataFrame,
    mapping_override: dict[str, str] | None = None,
    apply_corrections: bool = False,
    allow_duplicate_file: bool = False,
    ip: str | None = None,
) -> ImportJob:
    if not allow_duplicate_file:
        dup = db.scalar(
            select(ImportJob.id).where(
                ImportJob.business_id == tenant.business_id,
                ImportJob.file_sha256 == sha256,
                ImportJob.kind == kind,
                ImportJob.status == "completed",
            )
        )
        if dup:
            raise Conflict("This exact file was already imported", code="duplicate_file")

    prep = prepare(db, tenant, kind, raw, mapping_override)
    job = ImportJob(
        business_id=tenant.business_id,
        kind=kind,
        filename=filename,
        file_sha256=sha256,
        status="processing",
        row_count=len(raw),
        column_mapping=prep.mapping,
        created_by=tenant.user_id,
    )
    db.add(job)
    db.flush()

    # Savepoint: a load failure keeps the job record (status=failed) but rolls back partial data.
    try:
        with db.begin_nested():
            if kind == "products":
                summary = _load_products(db, tenant, prep)
            elif kind == "suppliers":
                summary = _load_suppliers(db, tenant, prep)
            elif kind == "sales":
                summary = _load_sales(db, tenant, prep, job.id)
            elif kind == "inventory_snapshots":
                summary = _load_snapshots(db, tenant, prep, job.id, apply_corrections)
            else:
                summary = _load_purchases(db, tenant, prep)
            db.flush()
        job.status = "completed"
    except Exception as exc:
        job.status = "failed"
        job.error = "The import could not be loaded. No data was written."
        summary = {}
        db.flush()
        audit(db, tenant, "import.failed", "import_job", job.id, {"kind": kind, "error": type(exc).__name__}, ip)
        _store_issues(db, tenant, job, prep)
        raise DomainError(job.error, code="import_failed", status_code=422) from exc

    _store_issues(db, tenant, job, prep)
    job.accepted_rows = len(raw) - len(prep.issues.rejected)
    job.rejected_rows = len(prep.issues.rejected)
    job.quality_score = prep.issues.score(len(raw))
    job.summary = summary
    job.completed_at = datetime.now(UTC)
    audit(db, tenant, "import.completed", "import_job", job.id, {"kind": kind, "rows": len(raw), **summary}, ip)
    db.flush()
    return job


def _store_issues(db: Session, tenant: Tenant, job: ImportJob, prep: Prepared) -> None:
    rows = prep.issues.rows[:MAX_STORED_ISSUES]
    if rows:
        db.execute(insert(DataQualityIssue), [{"business_id": tenant.business_id, "import_job_id": job.id, **r} for r in rows])


def preview(db: Session, tenant: Tenant, kind: str, raw: pd.DataFrame, override: dict[str, str] | None) -> dict[str, Any]:
    mapping = auto_map(kind, list(raw.columns), override)
    missing = missing_required(kind, mapping)
    sample = raw.head(5).to_dict(orient="records")
    if missing:
        return {
            "kind": kind,
            "detected_columns": list(raw.columns),
            "column_mapping": mapping,
            "missing_required": missing,
            "sample_rows": sample,
            "row_count": len(raw),
            "issues": [],
            "quality_score": 0.0,
        }
    prep = prepare(db, tenant, kind, raw, override)
    return {
        "kind": kind,
        "detected_columns": list(raw.columns),
        "column_mapping": mapping,
        "missing_required": [],
        "sample_rows": sample,
        "row_count": len(raw),
        "issues": prep.issues.rows[:200],
        "quality_score": prep.issues.score(len(raw)),
    }
