"""Authentication, business registration, membership and branch management."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.api.deps import DB, AdminTenant, CurrentPrincipal, CurrentTenant, client_ip
from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.security import Principal, issue_local_token, local_user_id
from app.models import Branch
from app.schemas.core import (
    BranchCreate,
    BranchOut,
    BranchUpdate,
    BusinessCreate,
    BusinessOut,
    DevLoginIn,
    MemberAdd,
    MemberOut,
    MembershipOut,
    MeOut,
    TokenOut,
)
from app.services import tenancy

router = APIRouter(tags=["auth & tenancy"])


@router.post("/auth/dev-login", response_model=TokenOut, summary="Development-only login (disabled in production)")
def dev_login(data: DevLoginIn, db: DB) -> TokenOut:
    settings = get_settings()
    if settings.auth_mode != "local" or settings.app_env == "production":
        raise DomainError("Local login is disabled; use Supabase Auth", status_code=404, code="not_found")
    token, ttl = issue_local_token(data.email)
    from app.core.db import set_tenant_context

    principal = Principal(user_id=local_user_id(data.email), email=data.email.lower())
    set_tenant_context(db, None, principal.user_id)
    tenancy.ensure_user(db, principal, data.full_name)
    return TokenOut(access_token=token, expires_in=ttl)


@router.get("/auth/me", response_model=MeOut)
def me(db: DB, principal: CurrentPrincipal) -> MeOut:
    user = tenancy.ensure_user(db, principal)
    return MeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        memberships=[
            MembershipOut(business_id=b.id, business_name=b.name, role=m.role, base_currency=b.base_currency)
            for m, b in tenancy.list_memberships(db, principal.user_id)
        ],
    )


@router.post(
    "/auth/business", response_model=BusinessOut, status_code=status.HTTP_201_CREATED, summary="Create a business (caller becomes owner)"
)
def create_business(data: BusinessCreate, db: DB, principal: CurrentPrincipal, request: Request) -> BusinessOut:
    return BusinessOut.model_validate(tenancy.create_business(db, principal, data, client_ip(request)))


@router.get("/business/members", response_model=list[MemberOut])
def members(db: DB, tenant: CurrentTenant) -> list[MemberOut]:
    return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role) for m, u in tenancy.list_members(db, tenant)]


@router.post("/business/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(data: MemberAdd, db: DB, tenant: AdminTenant, request: Request) -> MemberOut:
    m, u = tenancy.add_member(db, tenant, data, client_ip(request))
    return MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role)


@router.get("/branches", response_model=list[BranchOut])
def list_branches(db: DB, tenant: CurrentTenant) -> list[BranchOut]:
    rows = db.scalars(select(Branch).where(Branch.business_id == tenant.business_id).order_by(Branch.code))
    return [BranchOut.model_validate(b) for b in rows]


@router.post("/branches", response_model=BranchOut, status_code=status.HTTP_201_CREATED)
def create_branch(data: BranchCreate, db: DB, tenant: AdminTenant, request: Request) -> BranchOut:
    return BranchOut.model_validate(tenancy.create_branch(db, tenant, data, client_ip(request)))


@router.patch("/branches/{branch_id}", response_model=BranchOut)
def update_branch(branch_id: uuid.UUID, data: BranchUpdate, db: DB, tenant: AdminTenant, request: Request) -> BranchOut:
    return BranchOut.model_validate(tenancy.update_branch(db, tenant, branch_id, data, client_ip(request)))
