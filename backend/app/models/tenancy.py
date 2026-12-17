from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSON, Base, TenantOwned, Timestamped, UUIDPk

ROLES = ("owner", "admin", "manager", "viewer")
ROLE_RANK = {r: i for i, r in enumerate(reversed(ROLES))}  # viewer=0 ... owner=3


class User(Base, Timestamped):
    """Profile mirror of the Supabase Auth user (``id`` == ``auth.users.id``). No passwords here."""

    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    full_name: Mapped[str | None] = mapped_column(String(200))


class Business(Base, UUIDPk, Timestamped):
    __tablename__ = "businesses"
    name: Mapped[str] = mapped_column(String(200))
    country_code: Mapped[str] = mapped_column(String(2), default="LK", server_default="LK")
    base_currency: Mapped[str] = mapped_column(String(3), default="LKR", server_default="LKR")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Colombo", server_default="Asia/Colombo")


class BusinessMembership(Base, Timestamped):
    __tablename__ = "business_memberships"
    __table_args__ = (CheckConstraint(f"role IN {ROLES}", name="ck_membership_role"),)
    business_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(30))


class Branch(Base, TenantOwned, Timestamped):
    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("business_id", "code", name="uq_branch_code"),)
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(50))
    city: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class AuditLog(Base, TenantOwned):
    __tablename__ = "audit_logs"
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
