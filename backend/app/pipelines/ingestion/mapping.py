"""Flexible column mapping: small businesses export data with very different headers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class FieldSpec:
    name: str
    required: bool = False
    synonyms: tuple[str, ...] = field(default_factory=tuple)


def _f(name: str, required: bool = False, *syn: str) -> FieldSpec:
    return FieldSpec(name, required, syn)


SCHEMAS: dict[str, list[FieldSpec]] = {
    "products": [
        _f("sku", True, "item code", "itemcode", "product code", "code", "article", "item no", "part number", "barcode"),
        _f("name", True, "product name", "item name", "description", "item description", "product"),
        _f("category", False, "category name", "group", "item group", "department", "class"),
        _f("brand", False, "make", "manufacturer"),
        _f("unit", False, "uom", "unit of measure", "units"),
        _f("selling_price", False, "price", "retail price", "sales price", "mrp", "unit price"),
        _f("unit_cost", False, "cost", "cost price", "purchase price", "avg cost", "average cost"),
        _f("lead_time_days", False, "lead time", "leadtime", "supplier lead time"),
        _f("minimum_order_qty", False, "moq", "min order qty", "minimum order quantity", "min qty"),
        _f("pack_size", False, "pack", "case size", "box qty", "carton qty"),
        _f("supplier_code", False, "supplier", "vendor", "vendor code"),
        _f("size", False, "dimension", "dimensions"),
        _f("colour", False, "color", "shade"),
        _f("grade", False, "quality"),
    ],
    "suppliers": [
        _f("code", True, "supplier code", "vendor code", "id"),
        _f("name", True, "supplier name", "vendor", "vendor name", "company"),
        _f("contact_email", False, "email", "e-mail"),
        _f("phone", False, "telephone", "mobile", "contact number"),
        _f("lead_time_days", False, "lead time", "default lead time"),
        _f("lead_time_std_days", False, "lead time std", "lead time variability"),
    ],
    "sales": [
        _f("invoice_number", True, "invoice", "invoice no", "bill no", "receipt no", "document no", "doc no"),
        _f("date", True, "transaction date", "invoice date", "sale date", "bill date", "txn date"),
        _f("branch_code", True, "branch", "outlet", "store", "location", "shop"),
        _f("sku", True, "item code", "product code", "code", "article"),
        _f("quantity", True, "qty", "quantity sold", "sold qty", "units"),
        _f("unit_price", False, "price", "rate", "selling price"),
        _f("discount", False, "discount value", "disc", "discount amount"),
        _f("net_value", False, "amount", "line total", "net amount", "value", "total"),
        _f("customer_reference", False, "customer", "customer code", "customer id"),
        _f("transaction_type", False, "type", "txn type", "document type"),
        _f("unit", False, "uom"),
    ],
    "inventory_snapshots": [
        _f("date", True, "snapshot date", "count date", "stock date", "as of"),
        _f("branch_code", True, "branch", "outlet", "store", "location"),
        _f("sku", True, "item code", "product code", "code"),
        _f("quantity", True, "qty", "stock", "on hand", "stock on hand", "balance", "closing stock"),
    ],
    "purchases": [
        _f("po_number", True, "po", "po no", "purchase order", "order number", "grn no"),
        _f("order_date", True, "date", "po date"),
        _f("branch_code", True, "branch", "outlet", "store", "location"),
        _f("sku", True, "item code", "product code", "code"),
        _f("quantity", True, "qty", "ordered qty", "order qty"),
        _f("unit_cost", False, "cost", "price", "rate"),
        _f("supplier_code", False, "supplier", "vendor"),
        _f("expected_date", False, "eta", "expected delivery", "due date"),
        _f("received_date", False, "grn date", "delivery date", "received"),
        _f("received_quantity", False, "received qty", "grn qty"),
    ],
}


def normalise_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", h.lower()).strip()


def auto_map(kind: str, columns: list[str], override: dict[str, str] | None = None) -> dict[str, str | None]:
    """Return {canonical_field: source_column_or_None}. Explicit overrides win."""
    specs = SCHEMAS[kind]
    norm = {normalise_header(c): c for c in columns}
    mapping: dict[str, str | None] = {}
    used: set[str] = set()
    override = override or {}
    for spec in specs:
        src = override.get(spec.name)
        if src and src in columns:
            mapping[spec.name] = src
            used.add(src)
    for spec in specs:
        if spec.name in mapping:
            continue
        for candidate in (spec.name.replace("_", " "), *spec.synonyms):
            col = norm.get(normalise_header(candidate))
            if col and col not in used:
                mapping[spec.name] = col
                used.add(col)
                break
        else:
            mapping[spec.name] = None
    return mapping


def missing_required(kind: str, mapping: dict[str, str | None]) -> list[str]:
    return [s.name for s in SCHEMAS[kind] if s.required and not mapping.get(s.name)]
