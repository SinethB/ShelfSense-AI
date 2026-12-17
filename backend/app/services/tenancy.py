from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import Tenant
from app.core.db import set_tenant_context
from app.core.errors import Conflict, DomainError, NotFound
from app.core.security import Principal
from app.models import AuditLog, Branch, Business, BusinessMembership, User
from app.schemas.core import BranchCreate, BranchUpdate, BusinessCreate, MemberAdd


def audit(
    db: Session,
    tenant: Tenant | None,
    action: str,
    entity_type: str,
    entity_id: object | None = None,
    details: dict | None = None,
    ip: str | None = None,
    *,
    business_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> None:
    db.add(
        AuditLog(
            business_id=business_id or (tenant.business_id if tenant else None),
            user_id=user_id or (tenant.user_id if tenant else None),
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            details=details,
            ip_address=ip,
        )
    )


def ensure_user(db: Session, principal: Principal, full_name: str | None = None) -> User:
    user = db.get(User, principal.user_id)
    if user is None:
        user = User(id=principal.user_id, email=principal.email, full_name=full_name)
        db.add(user)
        db.flush()
    elif principal.email and user.email != principal.email:
        user.email = principal.email
    if full_name and not user.full_name:
        user.full_name = full_name
    return user


def list_memberships(db: Session, user_id: uuid.UUID) -> list[tuple[BusinessMembership, Business]]:
    rows = db.execute(
        select(BusinessMembership, Business)
        .join(Business, Business.id == BusinessMembership.business_id)
        .where(BusinessMembership.user_id == user_id)
        .order_by(Business.name)
    ).all()
    return [(m, b) for m, b in rows]


def create_business(db: Session, principal: Principal, data: BusinessCreate, ip: str | None) -> Business:
    ensure_user(db, principal)
    business_id = uuid.uuid4()
    # The RLS insert policy only allows creating the business currently in scope.
    set_tenant_context(db, business_id, principal.user_id)
    business = Business(id=business_id, **data.model_dump())
    db.add(business)
    db.flush()
    db.add(BusinessMembership(business_id=business_id, user_id=principal.user_id, role="owner"))
    audit(
        db,
        None,
        "business.create",
        "business",
        business_id,
        {"name": data.name},
        ip,
        business_id=business_id,
        user_id=principal.user_id,
    )
    db.flush()
    return business


def list_members(db: Session, tenant: Tenant) -> list[tuple[BusinessMembership, User]]:
    return [
        (m, u)
        for m, u in db.execute(
            select(BusinessMembership, User)
            .join(User, User.id == BusinessMembership.user_id)
            .where(BusinessMembership.business_id == tenant.business_id)
            .order_by(User.email)
        ).all()
    ]


def add_member(db: Session, tenant: Tenant, data: MemberAdd, ip: str | None) -> tuple[BusinessMembership, User]:
    if data.role == "owner" and tenant.role != "owner":
        raise DomainError("Only an owner can add another owner", status_code=403, code="forbidden")
    # Users must have signed in at least once (their profile mirrors the auth user).
    email = data.email.lower()
    db.execute(text("SELECT set_config('app.lookup_email', :e, true)"), {"e": email})
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    db.execute(text("SELECT set_config('app.lookup_email', '', true)"))
    if user is None:
        raise NotFound("No user with that e-mail has signed in yet. Ask them to sign in first.")
    existing = db.get(BusinessMembership, (tenant.business_id, user.id))
    if existing:
        raise Conflict("That user is already a member")
    membership = BusinessMembership(business_id=tenant.business_id, user_id=user.id, role=data.role)
    db.add(membership)
    audit(db, tenant, "member.add", "user", user.id, {"role": data.role}, ip)
    db.flush()
    return membership, user


def create_branch(db: Session, tenant: Tenant, data: BranchCreate, ip: str | None) -> Branch:
    exists = db.scalar(select(Branch.id).where(Branch.business_id == tenant.business_id, Branch.code == data.code))
    if exists:
        raise Conflict(f"Branch code '{data.code}' already exists")
    branch = Branch(business_id=tenant.business_id, **data.model_dump())
    db.add(branch)
    db.flush()
    audit(db, tenant, "branch.create", "branch", branch.id, data.model_dump(), ip)
    return branch


def update_branch(db: Session, tenant: Tenant, branch_id: uuid.UUID, data: BranchUpdate, ip: str | None) -> Branch:
    branch = db.get(Branch, branch_id)
    if branch is None or branch.business_id != tenant.business_id:
        raise NotFound("Branch not found")
    changes = data.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(branch, k, v)
    audit(db, tenant, "branch.update", "branch", branch.id, changes, ip)
    db.flush()
    return branch
