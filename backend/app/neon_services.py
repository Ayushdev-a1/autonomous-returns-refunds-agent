"""Managed identity and live-return capabilities from the linked Neon branch."""

from hashlib import sha256
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from backend.app.db import settings


def managed_subject(email: str, password: str) -> str:
    config = settings()
    base = urlsplit(config.neon_auth_base_url)
    if base.scheme != "https" or not base.hostname:
        raise HTTPException(503, "managed_auth_unavailable")
    try:
        result = httpx.post(
            config.neon_auth_base_url.rstrip("/") + "/sign-in/email",
            headers={"Origin": f"{base.scheme}://{base.netloc}"},
            json={"email": email, "password": password},
            timeout=6,
        )
        if result.status_code in (400, 401, 403, 422):
            raise HTTPException(401, "invalid_credentials")
        result.raise_for_status()
        subject = result.json()["user"]["id"]
        if not isinstance(subject, str) or not subject:
            raise ValueError("missing managed identity")
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(503, "managed_auth_unavailable") from None
    return subject


def live_return_capability(tenant, return_id):
    config = settings()
    if not all(
        (
            config.neon_branch_id,
            config.neon_function_host_suffix,
            config.neon_realtime_url,
            config.arr_neon_function_key,
        )
    ):
        raise HTTPException(503, "realtime_unavailable")
    suffix = config.neon_function_host_suffix.lstrip(".")
    endpoint = f"https://{config.neon_branch_id}-hello.{suffix}/seal"
    try:
        result = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {config.arr_neon_function_key}"},
            json={"signalKey": sha256(f"{tenant}:{return_id}".encode()).hexdigest()},
            timeout=8,
        )
        result.raise_for_status()
        capability = result.json()
        if not isinstance(capability, dict):
            raise TypeError("invalid capability")
    except (httpx.HTTPError, TypeError, ValueError):
        raise HTTPException(503, "realtime_unavailable") from None
    return {"url": config.neon_realtime_url, "query": capability}
