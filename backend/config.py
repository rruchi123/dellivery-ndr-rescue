"""Application settings and encryption utilities."""
from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass, field
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()


def _normalize_db_url(raw: str) -> str:
    url = raw.strip()
    if not url:
        return "sqlite:///./ndr_rescue.db"
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+psycopg" not in url and "+asyncpg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _derive_fernet_key(secret: str) -> bytes:
    """Return a valid Fernet key from ENCRYPTION_KEY or derive one safely from APP_SECRET_KEY."""
    raw = secret.strip().encode("utf-8")
    try:
        decoded = base64.urlsafe_b64decode(raw)
        if len(decoded) == 32:
            return raw
    except Exception:
        pass
    return base64.urlsafe_b64encode(hashlib.sha256(raw).digest())


@dataclass(frozen=True)
class Settings:
    database_url: str
    tms_base_url: str
    tms_api_key: str
    gemini_api_key: str
    gemini_model: str
    app_secret_key: str
    encryption_key: str
    webhook_secret: str
    ops_demo_email: str
    ops_demo_password: str
    enable_eval_hooks: bool
    app_base_url: str
    enable_background_sync: bool
    background_poll_interval_seconds: int
    reconcile_interval_seconds: int
    # Estimated cost constants for pilot reporting (USD per 1M tokens & INR/USD)
    llm_input_usd_per_1m: float = 0.25
    llm_output_usd_per_1m: float = 1.50
    usd_to_inr: float = 85.0
    whatsapp_cost_inr_per_conv: float = 0.80  # India utility conversation estimate (pilot assumption)
    allowed_origins: list[str] = field(default_factory=lambda: ["*"])

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def fernet(self) -> Fernet:
        source = self.encryption_key or self.app_secret_key or "dev-only-insecure-key"
        return Fernet(_derive_fernet_key(source))

    def encrypt_secret(self, plaintext: str) -> str:
        return self.fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt_secret(self, token: str) -> str:
        try:
            return self.fernet().decrypt(token.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored secret") from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    app_secret = os.getenv("APP_SECRET_KEY", "").strip() or "dev-local-secret-change-in-prod"
    enc_key = os.getenv("ENCRYPTION_KEY", "").strip() or app_secret
    return Settings(
        database_url=_normalize_db_url(os.getenv("DATABASE_URL", "")),
        tms_base_url=os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/"),
        tms_api_key=os.getenv("TMS_API_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        app_secret_key=app_secret,
        encryption_key=enc_key,
        webhook_secret=os.getenv("WEBHOOK_SECRET", "").strip() or "dev-webhook-secret",
        ops_demo_email=os.getenv("OPS_DEMO_EMAIL", "ops@dellivery.local").strip().lower(),
        ops_demo_password=os.getenv("OPS_DEMO_PASSWORD", "").strip() or "PilotOps-Demo!",
        enable_eval_hooks=os.getenv("ENABLE_EVAL_HOOKS", "false").strip().lower() in ("1", "true", "yes"),
        app_base_url=os.getenv("APP_BASE_URL", "http://localhost:8000").rstrip("/"),
        enable_background_sync=os.getenv("ENABLE_BACKGROUND_SYNC", "true").strip().lower() in ("1", "true", "yes"),
        background_poll_interval_seconds=max(60, int(os.getenv("BACKGROUND_POLL_INTERVAL_SECONDS", "900"))),
        reconcile_interval_seconds=max(60, int(os.getenv("RECONCILE_INTERVAL_SECONDS", "900"))),
    )
