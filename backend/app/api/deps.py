"""Request-scoped dependencies: DB transaction, authentication, tenant authorisation."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker, set_tenant_context
from app.core.rate_limit import limiter
from app.core.security import AuthError, Principal, verify_token
from app.models import ROLE_RANK, BusinessMembership

bearer = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    """One transaction per request; committed if the handler succeeds, rolled back otherwise."""
    session = get_sessionmaker()()
    try:
        session.begin()
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DB = Annotated[Session, Depends(get_db)]


def get_principal(db: DB, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", {"WWW-Authenticate": "Bearer"})
    try:
        principal = verify_token(creds.credentials)
    except AuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc), {"WWW-Authenticate": "Bearer"}) from exc
    set_tenant_context(db, None, principal.user_id)
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


@dataclass(frozen=True, slots=True)
class Tenant:
    business_id: uuid.UUID
    user_id: uuid.UUID
    role: str

    def at_least(self, role: str) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[role]


def get_tenant(
    db: DB,
    principal: CurrentPrincipal,
    x_business_id: Annotated[uuid.UUID, Header(alias="X-Business-Id")],
) -> Tenant:
    """Server-side membership verification, then scope the transaction for RLS."""
    role = db.scalar(
        select(BusinessMembership.role).where(
            BusinessMembership.business_id == x_business_id,
            BusinessMembership.user_id == principal.user_id,
        )
    )
    if role is None:
        # Same response whether the business does not exist or the user is not a member.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this business")
    set_tenant_context(db, x_business_id, principal.user_id)
    return Tenant(business_id=x_business_id, user_id=principal.user_id, role=role)


CurrentTenant = Annotated[Tenant, Depends(get_tenant)]


def require_role(minimum: str) -> Callable[[Tenant], Tenant]:
    def checker(tenant: CurrentTenant) -> Tenant:
        if not tenant.at_least(minimum):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires {minimum} role or higher")
        return tenant

    return checker


ManagerTenant = Annotated[Tenant, Depends(require_role("manager"))]
AdminTenant = Annotated[Tenant, Depends(require_role("admin"))]


def rate_limited(bucket: str, limit_attr: str, window_seconds: int) -> Callable[..., None]:
    def dependency(principal: CurrentPrincipal) -> None:
        limit = getattr(get_settings(), limit_attr)
        allowed, retry = limiter.hit(f"{bucket}:{principal.user_id}", limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Rate limit exceeded, please retry later",
                {"Retry-After": str(retry)},
            )

    return dependency


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
