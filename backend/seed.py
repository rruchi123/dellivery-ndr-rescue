"""Idempotent seed helpers for default tenant, demo ops login, and brand configs."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import hash_password
from backend.config import get_settings
from backend.models import BrandConfig, OpsUser, Tenant

logger = logging.getLogger(__name__)

DEFAULT_TENANT_ID = "tenant_default"
KNOWN_BRANDS = [
    "The Souled Store",
    "Bombay Shaving Co",
    "boAt",
    "Lenskart Lite",
    "Sugar Cosmetics",
    "Snitch",
    "Wakefit",
    "Bewakoof",
    "Plum",
    "Mamaearth",
]


def ensure_seed_data(db: Session) -> Tenant:
    settings = get_settings()
    tenant = db.get(Tenant, DEFAULT_TENANT_ID)
    api_key = settings.tms_api_key or "unconfigured-demo-key"
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    if tenant is None:
        tenant = Tenant(
            id=DEFAULT_TENANT_ID,
            name="Dellivery Pilot (Gurugram Desk)",
            tms_api_key_enc=settings.encrypt_secret(api_key),
            tms_api_key_hash=key_hash,
            is_eval_tenant=False,
            startup_cutoff_at=datetime.now(timezone.utc),
        )
        db.add(tenant)
        db.commit()
        db.refresh(tenant)
    elif settings.tms_api_key and tenant.tms_api_key_hash != key_hash:
        tenant.tms_api_key_enc = settings.encrypt_secret(api_key)
        tenant.tms_api_key_hash = key_hash
        db.commit()

    # Demo ops user
    user = db.execute(select(OpsUser).where(OpsUser.email == settings.ops_demo_email)).scalar_one_or_none()
    if user is None:
        db.add(
            OpsUser(
                tenant_id=tenant.id,
                email=settings.ops_demo_email,
                password_hash=hash_password(settings.ops_demo_password),
                name="Fatima (NDR Desk Lead)",
                role="lead",
            )
        )
        db.commit()

    # Per-brand config defaults
    existing_brands = {
        b.brand
        for b in db.execute(select(BrandConfig).where(BrandConfig.tenant_id == tenant.id)).scalars().all()
    }
    added = False
    for brand in KNOWN_BRANDS:
        if brand not in existing_brands:
            db.add(
                BrandConfig(
                    tenant_id=tenant.id,
                    brand=brand,
                    tone="warm",
                    allowed_actions=["reattempt", "address_update", "prepaid", "rto"],
                    languages=["en", "hinglish", "hi", "ta"],
                )
            )
            added = True
    if added:
        db.commit()
    return tenant
