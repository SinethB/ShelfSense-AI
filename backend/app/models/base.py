from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Numeric, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.core.db import Base

Qty = Numeric(14, 3)
Money = Numeric(14, 2)
BigMoney = Numeric(16, 2)
JSON = JSONB


class UUIDPk:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"), default=uuid.uuid4
    )


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenantOwned(UUIDPk):
    """Every business-owned record carries ``business_id`` (RLS key)."""

    @declared_attr
    def business_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)


__all__ = ["JSON", "Any", "Base", "BigMoney", "Decimal", "Money", "Qty", "TenantOwned", "Timestamped", "UUIDPk"]
