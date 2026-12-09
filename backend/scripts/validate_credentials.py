"""Validate local environment configuration without displaying secret values."""

from urllib.parse import urlsplit

from pydantic import ValidationError

from backend.app.db import postgres_url, settings


def main() -> int:
    try:
        config = settings()
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            print(f"Invalid setting: {'.'.join(map(str, error['loc']))}")
        return 1

    errors = []
    for name in (
        "database_url",
        "database_direct_url",
        "database_worker_url",
        "database_url_unpooled",
    ):
        raw = getattr(config, name)
        if raw:
            try:
                postgres_url(raw)
            except ValueError:
                errors.append(f"{name.upper()} must be a PostgreSQL connection URL")
    if config.jwt_secret and len(config.jwt_secret.encode()) < 32:
        errors.append("JWT_SECRET must contain at least 32 bytes")
    gateway = (config.llm_provider, config.llm_base_url, config.llm_model, config.llm_api_key)
    if any(gateway) and not all(gateway):
        errors.append("LLM_PROVIDER, LLM_BASE_URL, LLM_MODEL and LLM_API_KEY must be set together")
    if config.llm_provider and config.llm_provider.casefold() != "freellmapi":
        errors.append("The optional LLM_PROVIDER must be freellmapi")
    if errors:
        for error in errors:
            print(f"Invalid setting: {error}")
        return 1

    host = urlsplit(config.database_url).hostname or ""
    print("Configuration format valid")
    print("Neon runtime host:", "configured" if host.endswith(".neon.tech") else "not configured")
    print("JWT signing:", "configured" if config.jwt_secret else "not configured")
    print("Kaggle authentication:", "configured" if config.kaggle_api_token else "not configured")
    print("FreeLLMAPI gateway:", "configured" if all(gateway) else "not configured")
    print("Neon Auth:", "configured" if config.neon_auth_base_url else "not configured")
    print("Neon Realtime:", "configured" if config.neon_realtime_url else "not configured")
    print("Neon AI model:", "configured" if config.neon_ai_gateway_model else "not configured")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
