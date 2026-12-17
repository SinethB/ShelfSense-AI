"""Data-pipeline, ML output and system tables."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSON, Base, BigMoney, Qty, TenantOwned, Timestamped

IMPORT_KINDS = ("products", "sales", "inventory_snapshots", "suppliers", "purchases")


def _fk(table: str, ondelete: str = "CASCADE") -> ForeignKey:
    return ForeignKey(f"{table}.id", ondelete=ondelete)


class ModelRun(Base, TenantOwned):
    __tablename__ = "model_runs"
    model_name: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    run_status: Mapped[str] = mapped_column(String(30))  # queued | running | succeeded | failed
    metrics: Mapped[dict | None] = mapped_column(JSON)
    params: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelRegistry(Base, TenantOwned, Timestamped):
    __tablename__ = "model_registry"
    model_name: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    algorithm: Mapped[str] = mapped_column(String(100))
    training_period_start: Mapped[date | None] = mapped_column(Date)
    training_period_end: Mapped[date | None] = mapped_column(Date)
    feature_set_version: Mapped[str | None] = mapped_column(String(50))
    metrics: Mapped[dict | None] = mapped_column(JSON)
    artifact_uri: Mapped[str | None] = mapped_column(String(500))
    deployment_status: Mapped[str] = mapped_column(String(30), default="candidate")  # candidate|deployed|retired
    approval_status: Mapped[str] = mapped_column(String(30), default="auto")  # auto|approved|rejected


class ImportJob(Base, TenantOwned, Timestamped):
    __tablename__ = "import_jobs"
    __table_args__ = (CheckConstraint(f"kind IN {IMPORT_KINDS}", name="ck_import_kind"),)
    kind: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(30))  # processing | completed | failed | rejected
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    accepted_rows: Mapped[int] = mapped_column(Integer, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0)
    quality_score: Mapped[float | None] = mapped_column(Float)
    column_mapping: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DataQualityIssue(Base, TenantOwned):
    __tablename__ = "data_quality_issues"
    import_job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("import_jobs"), index=True)
    row_number: Mapped[int | None] = mapped_column(Integer)
    field: Mapped[str | None] = mapped_column(String(80))
    issue_type: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(20))  # error (row rejected) | warning | info
    message: Mapped[str] = mapped_column(String(500))
    raw_value: Mapped[str | None] = mapped_column(String(500))


class Forecast(Base, TenantOwned, Timestamped):
    __tablename__ = "forecasts"
    __table_args__ = (Index("idx_forecasts_lookup", "business_id", "product_id", "branch_id", "forecast_date"),)
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"))
    forecast_date: Mapped[date] = mapped_column(Date)
    horizon_days: Mapped[int] = mapped_column(Integer)
    p10: Mapped[Decimal] = mapped_column(Qty)
    p50: Mapped[Decimal] = mapped_column(Qty)
    p90: Mapped[Decimal] = mapped_column(Qty)
    model_version: Mapped[str] = mapped_column(String(100))
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"), index=True)


class ForecastExplanation(Base, TenantOwned, Timestamped):
    """Per-series SHAP drivers for the latest forecast."""

    __tablename__ = "forecast_explanations"
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"), index=True)
    drivers: Mapped[list] = mapped_column(JSON)
    summary: Mapped[str] = mapped_column(Text)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"))


class Anomaly(Base, TenantOwned, Timestamped):
    __tablename__ = "anomalies"
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"), index=True)
    anomaly_date: Mapped[date] = mapped_column(Date, index=True)
    anomaly_type: Mapped[str] = mapped_column(String(50))
    observed: Mapped[float] = mapped_column(Float)
    expected: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(20))
    detection_model: Mapped[str] = mapped_column(String(60))
    explanation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"))


class ProductSegment(Base, TenantOwned, Timestamped):
    __tablename__ = "product_segments"
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"), index=True)
    segment: Mapped[str] = mapped_column(String(50))
    cluster_label: Mapped[int] = mapped_column(Integer)
    features: Mapped[dict] = mapped_column(JSON)
    rationale: Mapped[str] = mapped_column(Text)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"))


class StockoutPrediction(Base, TenantOwned, Timestamped):
    __tablename__ = "stockout_predictions"
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"), index=True)
    horizon_days: Mapped[int] = mapped_column(Integer)
    probability: Mapped[float] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(20))
    days_of_cover: Mapped[float | None] = mapped_column(Float)
    available_stock: Mapped[float] = mapped_column(Float)
    features: Mapped[dict | None] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(100))
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"))


class Recommendation(Base, TenantOwned, Timestamped):
    """A replenishment or transfer suggestion with all calculation inputs stored for traceability."""

    __tablename__ = "recommendations"
    __table_args__ = (
        CheckConstraint("rec_type IN ('reorder','transfer')", name="ck_rec_type"),
        CheckConstraint("status IN ('pending','approved','dismissed','superseded')", name="ck_rec_status"),
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"), index=True)
    source_branch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    rec_type: Mapped[str] = mapped_column(String(20))
    suggested_quantity: Mapped[Decimal] = mapped_column(Qty)
    reorder_point: Mapped[Decimal | None] = mapped_column(Qty)
    safety_stock: Mapped[Decimal | None] = mapped_column(Qty)
    inventory_position: Mapped[Decimal | None] = mapped_column(Qty)
    estimated_cost: Mapped[Decimal | None] = mapped_column(BigMoney)
    order_by_date: Mapped[date | None] = mapped_column(Date)
    priority: Mapped[float] = mapped_column(Float, default=0)
    inputs: Mapped[dict] = mapped_column(JSON)
    explanation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("model_runs", "SET NULL"))


class Notification(Base, TenantOwned, Timestamped):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # null = all members
    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantConversation(Base, TenantOwned, Timestamped):
    __tablename__ = "assistant_conversations"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    title: Mapped[str] = mapped_column(String(200))


class AssistantMessage(Base, TenantOwned, Timestamped):
    __tablename__ = "assistant_messages"
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("assistant_conversations"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(60))
    evidence: Mapped[dict | None] = mapped_column(JSON)


__all__ = [
    "Anomaly",
    "AssistantConversation",
    "AssistantMessage",
    "DataQualityIssue",
    "Forecast",
    "ForecastExplanation",
    "ImportJob",
    "ModelRegistry",
    "ModelRun",
    "Notification",
    "ProductSegment",
    "Recommendation",
    "StockoutPrediction",
]
