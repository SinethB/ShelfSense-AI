"""Pydantic request/response schemas (API contract)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

T = TypeVar("T")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")]
Sku = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._/-]+$")]
Role = Literal["owner", "admin", "manager", "viewer"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


# --- auth / tenancy ---------------------------------------------------------------------
class DevLoginIn(BaseModel):
    email: EmailStr
    full_name: Name | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int


class MembershipOut(BaseModel):
    business_id: uuid.UUID
    business_name: str
    role: Role
    base_currency: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str | None
    full_name: str | None
    memberships: list[MembershipOut]


class BusinessCreate(BaseModel):
    name: Name
    country_code: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] = "LK"
    base_currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "LKR"


class BusinessOut(ORM):
    id: uuid.UUID
    name: str
    country_code: str
    base_currency: str
    created_at: datetime


class MemberAdd(BaseModel):
    email: EmailStr
    role: Role = "viewer"


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str | None
    full_name: str | None
    role: Role


class BranchCreate(BaseModel):
    name: Name
    code: Code
    city: Annotated[str, StringConstraints(max_length=100)] | None = None


class BranchUpdate(BaseModel):
    name: Name | None = None
    city: Annotated[str, StringConstraints(max_length=100)] | None = None
    is_active: bool | None = None


class BranchOut(ORM):
    id: uuid.UUID
    name: str
    code: str
    city: str | None
    is_active: bool


# --- catalogue ----------------------------------------------------------------------------
class SupplierCreate(BaseModel):
    code: Code
    name: Name
    contact_email: EmailStr | None = None
    phone: Annotated[str, StringConstraints(max_length=40)] | None = None
    default_lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    lead_time_std_days: Annotated[Decimal, Field(ge=0, le=180)] | None = None


class SupplierOut(ORM):
    id: uuid.UUID
    code: str
    name: str
    contact_email: str | None
    default_lead_time_days: int | None
    lead_time_std_days: Decimal | None


class ProductBase(BaseModel):
    name: Name
    category: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    brand: Annotated[str, StringConstraints(max_length=120)] | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)] = "pcs"
    attributes: dict[str, str] | None = None
    selling_price: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] | None = None
    unit_cost: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] | None = None
    lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    lead_time_std_days: Annotated[Decimal, Field(ge=0, le=180)] | None = None
    minimum_order_qty: Annotated[Decimal, Field(ge=0)] | None = None
    pack_size: Annotated[Decimal, Field(gt=0)] | None = None
    primary_supplier_id: uuid.UUID | None = None


class ProductCreate(ProductBase):
    sku: Sku


class ProductUpdate(BaseModel):
    name: Name | None = None
    category: str | None = None
    brand: str | None = None
    selling_price: Annotated[Decimal, Field(ge=0)] | None = None
    unit_cost: Annotated[Decimal, Field(ge=0)] | None = None
    lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    minimum_order_qty: Annotated[Decimal, Field(ge=0)] | None = None
    pack_size: Annotated[Decimal, Field(gt=0)] | None = None
    is_active: bool | None = None


class ProductOut(BaseModel):
    id: uuid.UUID
    sku: str
    name: str
    category: str | None
    brand: str | None
    unit: str
    attributes: dict[str, Any] | None
    selling_price: Decimal | None
    unit_cost: Decimal | None
    lead_time_days: int | None
    minimum_order_qty: Decimal | None
    pack_size: Decimal | None
    is_active: bool
    stock_on_hand: float | None = None
    segment: str | None = None


# --- inventory ------------------------------------------------------------------------------
class StockAdjustmentIn(BaseModel):
    branch_id: uuid.UUID
    product_id: uuid.UUID
    quantity_delta: Annotated[Decimal, Field(max_digits=14, decimal_places=3)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    event_type: Literal["adjustment", "correction"] = "adjustment"


class TransferIn(BaseModel):
    from_branch_id: uuid.UUID
    to_branch_id: uuid.UUID
    product_id: uuid.UUID
    quantity: Annotated[Decimal, Field(gt=0)]
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


class InventoryBalanceOut(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    category: str | None
    branch_id: uuid.UUID
    branch_code: str
    quantity: float
    stock_value: float
    avg_daily_demand: float
    days_of_cover: float | None


class InventoryEventOut(ORM):
    id: uuid.UUID
    branch_id: uuid.UUID
    product_id: uuid.UUID
    event_type: str
    quantity_delta: Decimal
    reference_type: str | None
    note: str | None
    occurred_at: datetime


# --- imports ------------------------------------------------------------------------------------
ImportKind = Literal["products", "sales", "inventory_snapshots", "suppliers", "purchases"]


class DataQualityIssueOut(ORM):
    row_number: int | None
    field: str | None
    issue_type: str
    severity: str
    message: str
    raw_value: str | None


class ImportJobOut(ORM):
    id: uuid.UUID
    kind: str
    filename: str
    status: str
    row_count: int
    accepted_rows: int
    rejected_rows: int
    quality_score: float | None
    column_mapping: dict[str, Any] | None
    summary: dict[str, Any] | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None


class ImportJobDetail(ImportJobOut):
    issues: list[DataQualityIssueOut]


class ImportPreviewOut(BaseModel):
    kind: ImportKind
    detected_columns: list[str]
    column_mapping: dict[str, str | None]
    missing_required: list[str]
    sample_rows: list[dict[str, Any]]
    row_count: int
    issues: list[DataQualityIssueOut]
    quality_score: float


# --- analytics & intelligence -----------------------------------------------------------------
class KPI(BaseModel):
    key: str
    label: str
    value: float | None
    unit: str | None = None
    change_pct: float | None = None
    hint: str | None = None


class TrendPoint(BaseModel):
    date: date
    value: float


class BranchPerformance(BaseModel):
    branch_id: uuid.UUID
    branch_name: str
    sales_value: float
    stock_value: float
    stockout_risks: int
    turnover: float | None


class DashboardOut(BaseModel):
    period_days: int
    currency: str
    as_of: date | None
    kpis: list[KPI]
    sales_trend: list[TrendPoint]
    branches: list[BranchPerformance]
    top_risks: list[dict[str, Any]]
    category_mix: list[dict[str, Any]]
    last_model_run: dict[str, Any] | None


class ForecastPoint(BaseModel):
    date: date
    p10: float
    p50: float
    p90: float


class ForecastSeriesOut(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    branch_id: uuid.UUID
    branch_code: str
    model_version: str
    history: list[TrendPoint]
    forecast: list[ForecastPoint]
    totals: dict[str, dict[str, float]]
    explanation: dict[str, Any] | None


class ForecastSummaryRow(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    branch_id: uuid.UUID
    branch_code: str
    d7: float
    d14: float
    d30: float
    d30_p10: float
    d30_p90: float


class AnomalyOut(BaseModel):
    id: uuid.UUID
    sku: str
    product_name: str
    branch_code: str
    anomaly_date: date
    anomaly_type: str
    observed: float
    expected: float
    score: float
    severity: str
    detection_model: str
    explanation: str
    status: str


class SegmentOut(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    segment: str
    features: dict[str, Any]
    rationale: str


class StockoutRiskOut(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    branch_id: uuid.UUID
    branch_code: str
    probability: float
    risk_level: str
    days_of_cover: float | None
    available_stock: float
    horizon_days: int
    model_version: str


class RecommendationOut(BaseModel):
    id: uuid.UUID
    rec_type: str
    product_id: uuid.UUID
    sku: str
    name: str
    branch_id: uuid.UUID
    branch_code: str
    source_branch_code: str | None
    suggested_quantity: float
    reorder_point: float | None
    safety_stock: float | None
    inventory_position: float | None
    estimated_cost: float | None
    order_by_date: date | None
    priority: float
    inputs: dict[str, Any]
    explanation: str
    status: str
    created_at: datetime


class RecommendationDecision(BaseModel):
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


class ModelRunOut(ORM):
    id: uuid.UUID
    model_name: str
    model_version: str
    run_status: str
    metrics: dict[str, Any] | None
    error: str | None
    started_at: datetime | None
    completed_at: datetime | None


class NotificationOut(ORM):
    id: uuid.UUID
    kind: str
    severity: str
    title: str
    body: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    read_at: datetime | None
    created_at: datetime


class ChatIn(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    conversation_id: uuid.UUID | None = None


class ChatOut(BaseModel):
    conversation_id: uuid.UUID
    answer: str
    intent: str
    evidence: list[dict[str, Any]]
    generated_by: Literal["llm", "template"]
    suggestions: list[str]
