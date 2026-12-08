"""Tenant-local authentication and role checks."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import Connection
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend.app.db import settings, tenant_transaction

TENANT_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}$"
USERNAME_PATTERN = r"^[a-z0-9][a-z0-9_.@+-]{0,127}$"
ROLES = ("customer", "agent", "approver", "finance", "viewer")
ISSUER = "arr-api"
AUDIENCE = "arr"
passwords = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    tenant: str = Field(pattern=TENANT_PATTERN)
    username: str = Field(pattern=USERNAME_PATTERN)
    password: SecretStr = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class Principal:
    tenant: str
    username: str
    role: str
    customer_unique_id: str | None


@dataclass
class Session:
    conn: Connection
    principal: Principal

    @property
    def tenant(self):
        return self.principal.tenant

    @property
    def customer_id(self):
        return self.principal.customer_unique_id

    def require(self, *roles: str):
        if self.principal.role not in roles:
            raise HTTPException(403, "insufficient_role")


def signing_key():
    key = settings().jwt_secret
    if len(key.encode()) < 32:
        raise HTTPException(503, "authentication_unavailable")
    return key


def unauthorized():
    return HTTPException(401, "invalid_credentials", headers={"WWW-Authenticate": "Bearer"})


@lru_cache
def dummy_password_hash():
    return passwords.hash("unused dummy password for unknown identities")


def login(body: Login):
    key = signing_key()
    with tenant_transaction(body.tenant) as conn:
        member = conn.execute(
            "SELECT password_hash, active FROM arr.memberships WHERE tenant_id=%s AND username=%s",
            (body.tenant, body.username),
        ).fetchone()
    password_hash = member["password_hash"] if member else dummy_password_hash()
    verified = passwords.verify(body.password.get_secret_value(), password_hash)
    if not verified or not member or not member["active"]:
        raise unauthorized()
    now = datetime.now(UTC)
    ttl = timedelta(minutes=settings().jwt_access_token_expire_minutes)
    token = jwt.encode(
        {
            "sub": body.username,
            "tenant": body.tenant,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + ttl,
        },
        key,
        algorithm="HS256",
    )
    return {"access_token": token, "token_type": "bearer", "expires_in": int(ttl.total_seconds())}


def authenticated(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials is None:
        raise unauthorized()
    try:
        claims = jwt.decode(
            credentials.credentials,
            signing_key(),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "tenant", "iss", "aud", "iat", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise unauthorized() from None
    tenant, username = claims["tenant"], claims["sub"]
    if not isinstance(tenant, str):
        raise unauthorized()
    with tenant_transaction(tenant) as conn:
        member = conn.execute(
            """SELECT role, customer_unique_id FROM arr.memberships
               WHERE tenant_id=%s AND username=%s AND active""",
            (tenant, username),
        ).fetchone()
        if member is None:
            raise unauthorized()
        yield Session(
            conn, Principal(tenant, username, member["role"], member["customer_unique_id"])
        )


Authenticated = Annotated[Session, Depends(authenticated, scope="function")]
