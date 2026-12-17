"""Import every model so ``Base.metadata`` is complete (Alembic autogenerate relies on it)."""

from app.models.base import Base
from app.models.catalog import Category, Product, Supplier
from app.models.intelligence import (
    Anomaly,
    AssistantConversation,
    AssistantMessage,
    DataQualityIssue,
    Forecast,
    ForecastExplanation,
    ImportJob,
    ModelRegistry,
    ModelRun,
    Notification,
    ProductSegment,
    Recommendation,
    StockoutPrediction,
)
from app.models.tenancy import ROLE_RANK, ROLES, AuditLog, Branch, Business, BusinessMembership, User
from app.models.transactions import (
    EVENT_TYPES,
    InventoryEvent,
    PurchaseOrder,
    PurchaseOrderItem,
    Sale,
    SaleItem,
    StockSnapshot,
)

# Tables that carry business_id and get the standard tenant RLS policy.
TENANT_TABLES = [t.name for t in Base.metadata.sorted_tables if "business_id" in t.c and t.name not in ("business_memberships",)]

__all__ = [
    "EVENT_TYPES",
    "ROLES",
    "ROLE_RANK",
    "TENANT_TABLES",
    "Anomaly",
    "AssistantConversation",
    "AssistantMessage",
    "AuditLog",
    "Base",
    "Branch",
    "Business",
    "BusinessMembership",
    "Category",
    "DataQualityIssue",
    "Forecast",
    "ForecastExplanation",
    "ImportJob",
    "InventoryEvent",
    "ModelRegistry",
    "ModelRun",
    "Notification",
    "Product",
    "ProductSegment",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Recommendation",
    "Sale",
    "SaleItem",
    "StockSnapshot",
    "StockoutPrediction",
    "Supplier",
    "User",
]
