"""Password hashing (stdlib scrypt) and HMAC-signed session tokens for /ops."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import get_db
from backend.models import OpsUser

COOKIE_NAME = "ndr_ops_session"
SESSION_TTL_SECONDS = 60 * 60 * 12  # 12 hours


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=2**14, r=8, p=1)
    return f"scrypt${salt}${base64.b64encode(dk).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, b64_dk = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(b64_dk.encode("ascii"))
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=2**14, r=8, p=1)
        return hmac.compare_digest(expected, actual)
    except Exception:
        return False


def create_session_token(user: OpsUser) -> str:
    payload = {
        "uid": user.id,
        "tid": user.tenant_id,
        "email": user.email,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(get_settings().app_secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def decode_session_token(token: str) -> dict | None:
    try:
        raw, sig = token.split(".", 1)
        expected = hmac.new(
            get_settings().app_secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


def get_current_ops_user(request: Request, db: Session = Depends(get_db)) -> OpsUser:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    payload = decode_session_token(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    user = db.get(OpsUser, payload["uid"])
    if not user or user.tenant_id != payload.get("tid"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session user")
    return user
