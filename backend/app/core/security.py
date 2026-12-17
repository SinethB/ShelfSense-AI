"""JWT verification.

* ``supabase`` mode verifies access tokens issued by Supabase Auth, using the project's
  JWKS endpoint (asymmetric keys) or, for legacy projects, the shared HS256 secret.
* ``local`` mode exists only for development and tests; it signs short-lived HS256 tokens
  for a given e-mail address. It is refused in production by ``Settings``.

ShelfSense never stores passwords itself.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt

from app.core.config import Settings, get_settings

LOCAL_ISSUER = "shelfsense-local"
_LOCAL_NAMESPACE = uuid.UUID("6f1c2a4e-5d1b-4b8e-9a43-2f6d8c1e7b90")


class AuthError(Exception):
    """Raised for any token problem. The message is safe to show to clients."""


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: uuid.UUID
    email: str | None


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def local_user_id(email: str) -> uuid.UUID:
    return uuid.uuid5(_LOCAL_NAMESPACE, email.strip().lower())


def issue_local_token(email: str, settings: Settings | None = None) -> tuple[str, int]:
    settings = settings or get_settings()
    if settings.auth_mode != "local" or settings.app_env == "production":
        raise AuthError("Local login is disabled")
    now = datetime.now(UTC)
    ttl = settings.local_token_ttl_minutes * 60
    claims = {
        "sub": str(local_user_id(email)),
        "email": email.strip().lower(),
        "aud": settings.jwt_audience,
        "iss": LOCAL_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "role": "authenticated",
    }
    return jwt.encode(claims, settings.local_jwt_secret, algorithm="HS256"), ttl


def verify_token(token: str, settings: Settings | None = None) -> Principal:
    settings = settings or get_settings()
    options = {"require": ["exp", "sub", "aud"]}
    try:
        if settings.auth_mode == "local":
            claims = jwt.decode(
                token,
                settings.local_jwt_secret,
                algorithms=["HS256"],
                audience=settings.jwt_audience,
                issuer=LOCAL_ISSUER,
                options=options,
            )
        else:
            header = jwt.get_unverified_header(token)
            issuer = f"{settings.supabase_url.rstrip('/')}/auth/v1" if settings.supabase_url else None
            if header.get("alg") == "HS256":
                if not settings.supabase_jwt_secret:
                    raise AuthError("Unsupported token signature")
                key: object = settings.supabase_jwt_secret
                algorithms = ["HS256"]
            else:
                if not settings.supabase_url:
                    raise AuthError("Authentication is not configured")
                jwks = _jwks_client(f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")
                key = jwks.get_signing_key_from_jwt(token).key
                algorithms = ["RS256", "ES256"]
            claims = jwt.decode(
                token,
                key,  # type: ignore[arg-type]
                algorithms=algorithms,
                audience=settings.jwt_audience,
                issuer=issuer,
                options=options,
            )
    except AuthError:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Token has expired") from exc
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthError("Invalid authentication token") from exc

    try:
        user_id = uuid.UUID(str(claims["sub"]))
    except ValueError as exc:
        raise AuthError("Invalid token subject") from exc
    return Principal(user_id=user_id, email=claims.get("email"))
