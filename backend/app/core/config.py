import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class Settings(BaseSettings):
    DATABASE_URL: str
    MIGRATION_DATABASE_URL: Optional[str] = None
    STATEMENT_TIMEOUT_MS: int = 30000
    IDLE_IN_TRANSACTION_TIMEOUT_MS: int = 60000
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30
    TRUSTED_PROXIES: str = "127.0.0.1,::1"
    POSTGRES_SSL_MODE: Optional[str] = None  # None, "disable", "require", "verify-ca", "verify-full"
    POSTGRES_CA_CERT_PATH: Optional[str] = None
    POSTGRES_CLIENT_CERT_PATH: Optional[str] = None
    POSTGRES_CLIENT_KEY_PATH: Optional[str] = None
    ACCOUNT_RATE_LIMIT_KEY: Optional[str] = None
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    UPLOAD_DIRECTORY: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 200
    DELETE_UPLOADED_ZIP_AFTER_INDEXING: bool = True
    
    GITHUB_CLIENT_ID: Optional[str] = None
    GITHUB_CLIENT_SECRET: Optional[str] = None
    GITHUB_TOKEN: Optional[str] = None
    CREDENTIAL_ENCRYPTION_KEY: Optional[str] = None
    OLD_CREDENTIAL_ENCRYPTION_KEY: Optional[str] = None
    FRONTEND_URL: str = "http://localhost:3000"
    GITHUB_REDIRECT_URI: str = "http://localhost:8000/auth/github/callback"
    
    LLM_PROVIDER: str = "gemini"
    CHAT_MODEL: str = "gemini-3.1-flash-lite"
    GEMINI_FREE_TIER_PIN: Optional[str] = None
    EMBEDDING_MODEL: str = "gemini-embedding-2"
    EMBEDDING_DIMENSIONS: int = 768
    GEMINI_API_KEY: Optional[str] = None
    
    LOG_LEVEL: str = "INFO"
    ENVIRONMENT: str = "development"

    # Email Verification & Password Reset (Dev-only auto-verification disabled by default)
    DEV_AUTO_VERIFY_USERS: bool = False
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 1025
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM: str = "no-reply@codebase-ai.local"
    SMTP_USE_TLS: bool = False

    # Centralized AI Spending & Budget Controls
    # Defaults to True (kill switch active / fail-safe). Paid operations are blocked
    # unless AI_SPENDING_KILL_SWITCH is explicitly set to False in environment configuration.
    AI_SPENDING_KILL_SWITCH: bool = True
    DAILY_AI_BUDGET_USD: float = 10.00
    MONTHLY_AI_BUDGET_USD: float = 50.00
    USER_DAILY_AI_BUDGET_USD: float = 2.00
    MAX_REQUEST_ESTIMATED_COST_USD: float = 0.50
    MAX_REQUEST_INPUT_TOKENS: int = 128_000
    MAX_REQUEST_OUTPUT_TOKENS: int = 8_192
    DEFAULT_GENERATION_OUTPUT_TOKENS: int = 2_048
    DEFAULT_STREAMING_OUTPUT_TOKENS: int = 4_096
    # Per-worker retry ceilings (requests/minute, input tokens/minute, requests/day).
    # Set any component to zero to suppress retries for that model.
    CHAT_RETRY_LIMITS: tuple[int, int, int] = (4, 200_000, 16)
    EMBEDDING_RETRY_LIMITS: tuple[int, int, int] = (85, 25_000, 850)
    MAX_FREE_REINDEX_CHUNKS: int = 150
    MAX_INDEXING_CHUNKS_PER_RUN: int = 500
    DISPATCH_CLAIM_TTL_SECONDS: int = 300
    STALE_DISPATCH_RECOVERY_INTERVAL_SECONDS: int = 60

    model_config = SettingsConfigDict(
        env_file=(os.path.join(BASE_DIR, ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()


INSECURE_JWT_SECRETS = {
    "your_super_secure_random_string",
    "supersecretkey",
    "secret",
    "changeme",
    "password",
    "your-secret-key",
    "default",
    "123456",
}

def validate_production_configuration(s: Optional[Settings] = None) -> None:
    """
    Validates that production and audit environment variables are properly configured and safe.
    Enforces that:
    1. JWT_SECRET is >= 32 chars and not a known placeholder or weak default.
    2. CREDENTIAL_ENCRYPTION_KEY is present and distinct from JWT_SECRET.
    3. CORS_ORIGINS does not include wildcard '*' with credentials.
    4. DATABASE_URL is not using insecure default local credentials.
    5. AI budget limits are strictly positive and coherent.
    6. Token bounds are strictly positive.
    7. AI_SPENDING_KILL_SWITCH is explicitly configured in production and audit environments.
       - Missing configuration cannot silently permit paid operations in environments requiring
         a disabled-spending state.
       - In audit environments, AI_SPENDING_KILL_SWITCH must be True.

    Explicit Procedure for Deliberately Enabling Paid API Calls Later:
    1. Verify and configure all hard spending caps (DAILY_AI_BUDGET_USD, MONTHLY_AI_BUDGET_USD,
       USER_DAILY_AI_BUDGET_USD, MAX_REQUEST_ESTIMATED_COST_USD).
    2. Explicitly set AI_SPENDING_KILL_SWITCH=false in the production environment / secret manager.
    3. Restart the backend application service.
    4. Verify via /budget/summary endpoint that kill_switch_status is 'DISABLED' and
       kill_switch_active is False.
    5. Monitor the api_usage_ledger and /budget/summary to confirm all provider costs are bounded.

    Raises RuntimeError on any configuration security violation.
    """
    cfg = s or settings
    env = getattr(cfg, "ENVIRONMENT", "").lower()
    if env not in ("production", "prod", "staging", "audit"):
        return

    errors = []

    # 0. Dev auto-verification is strictly forbidden outside local development
    if getattr(cfg, "DEV_AUTO_VERIFY_USERS", False):
        errors.append("DEV_AUTO_VERIFY_USERS cannot be True in production, staging, or audit environments.")

    # In audit environments, spending must be disabled (kill switch active)
    # Check explicit configuration of AI_SPENDING_KILL_SWITCH
    is_kill_switch_explicit = (
        ("AI_SPENDING_KILL_SWITCH" in getattr(cfg, "model_fields_set", set()))
        or ("AI_SPENDING_KILL_SWITCH" in os.environ)
    )
    kill_switch_val = getattr(cfg, "AI_SPENDING_KILL_SWITCH", None)

    if env == "audit":
        if not is_kill_switch_explicit:
            errors.append("AI_SPENDING_KILL_SWITCH must be explicitly configured in audit environments.")
        if kill_switch_val is not True:
            errors.append("AI_SPENDING_KILL_SWITCH must be True in audit environments to guarantee spending safety.")

    # 1. JWT_SECRET checks
    jwt_secret = getattr(cfg, "JWT_SECRET", None) or ""
    if not jwt_secret.strip():
        errors.append("JWT_SECRET must be configured in production.")
    else:
        if len(jwt_secret.strip()) < 32:
            errors.append("JWT_SECRET must be at least 32 characters long in production.")
        if jwt_secret.strip().lower() in INSECURE_JWT_SECRETS:
            errors.append("JWT_SECRET is using an insecure default or placeholder string.")

    # 2. CREDENTIAL_ENCRYPTION_KEY checks
    cred_key = getattr(cfg, "CREDENTIAL_ENCRYPTION_KEY", None) or ""
    if not cred_key.strip():
        errors.append("CREDENTIAL_ENCRYPTION_KEY must be configured in production.")
    elif cred_key.strip() == jwt_secret.strip():
        errors.append("CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET.")

    # 3. CORS_ORIGINS checks
    cors = getattr(cfg, "CORS_ORIGINS", "") or ""
    origins = [o.strip() for o in cors.split(",") if o.strip()]
    if "*" in origins:
        errors.append("CORS_ORIGINS cannot allow wildcard '*' in production when credentials are enabled.")

    # 4. DATABASE_URL checks
    db_url = getattr(cfg, "DATABASE_URL", "") or ""
    if not db_url.strip():
        errors.append("DATABASE_URL must be configured in production.")
    elif "postgres:postgres@localhost" in db_url:
        errors.append("DATABASE_URL is using default postgres:postgres localhost credentials in production.")

    # 4b. PostgreSQL TLS & Server Certificate Verification checks
    if env in ("production", "prod", "staging"):
        ssl_mode = getattr(cfg, "POSTGRES_SSL_MODE", None)
        ca_cert = getattr(cfg, "POSTGRES_CA_CERT_PATH", None)

        from urllib.parse import urlparse, parse_qs
        parsed_url = urlparse(db_url)
        query_params = parse_qs(parsed_url.query)
        url_sslmode = query_params.get("sslmode", [None])[0] or query_params.get("ssl", [None])[0]
        effective_sslmode = (ssl_mode or url_sslmode or "").strip().lower()

        if not effective_sslmode:
            errors.append("PostgreSQL TLS enforcement required in staging and production. Missing TLS configuration ('verify-full' required).")
        elif effective_sslmode in ("disable", "none", "off", "allow", "prefer"):
            errors.append(f"PostgreSQL TLS cannot be '{effective_sslmode}' in staging and production. Encrypted TLS with certificate verification ('verify-full') is mandatory.")
        elif effective_sslmode == "require":
            errors.append("PostgreSQL TLS in staging and production requires full certificate and hostname verification ('verify-full'). 'ssl=require' is not equivalent to certificate verification.")
        elif effective_sslmode not in ("verify-full", "verify-ca"):
            errors.append(f"Invalid POSTGRES_SSL_MODE '{effective_sslmode}'. Must be 'verify-full' in production and staging.")

        if ca_cert and not os.path.isfile(ca_cert):
            errors.append("Configured POSTGRES_CA_CERT_PATH does not exist or is not a readable file.")

    # 5. AI Budget limits check
    daily_budget = getattr(cfg, "DAILY_AI_BUDGET_USD", 0.0)
    monthly_budget = getattr(cfg, "MONTHLY_AI_BUDGET_USD", 0.0)
    if daily_budget <= 0.0 or monthly_budget <= 0.0:
        errors.append("DAILY_AI_BUDGET_USD and MONTHLY_AI_BUDGET_USD must be positive amounts in production.")
    elif daily_budget > monthly_budget:
        errors.append("DAILY_AI_BUDGET_USD cannot exceed MONTHLY_AI_BUDGET_USD.")

    # 6. Token limits check
    if getattr(cfg, "MAX_REQUEST_INPUT_TOKENS", 0) <= 0:
        errors.append("MAX_REQUEST_INPUT_TOKENS must be a positive integer in production.")
    if getattr(cfg, "MAX_REQUEST_OUTPUT_TOKENS", 0) <= 0:
        errors.append("MAX_REQUEST_OUTPUT_TOKENS must be a positive integer in production.")

    # 7. Kill-switch check in production
    if env in ("production", "prod"):
        if not is_kill_switch_explicit:
            errors.append("AI_SPENDING_KILL_SWITCH must be explicitly configured in production environments.")
        if not isinstance(kill_switch_val, bool):
            errors.append("AI_SPENDING_KILL_SWITCH must be a valid boolean in production.")

    # 8. Google GenAI SDK compatibility check for token preflight transport
    try:
        from app.services.gemini_service import check_google_sdk_compatibility
        check_google_sdk_compatibility()
    except Exception as sdk_err:
        errors.append(f"Google GenAI SDK compatibility check failed: {sdk_err}")

    if errors:
        msg = f"{env.upper()} CONFIGURATION ERRORS:\n- " + "\n- ".join(errors)
        raise RuntimeError(msg)


