"""PII masking and safe logging filter.

Legal requirement: never send customer names, phone numbers, emails, or addresses
to third-party AI APIs, and never log them or API keys.
"""
from __future__ import annotations

import logging
import re

PHONE_RE = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}|\b\d{10,12}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}")
PINCODE_RE = re.compile(r"\b[1-9]\d{5}\b")
HOUSE_ADDR_RE = re.compile(
    r"(?i)\b(?:flat|house|h\.?\s*no|plot|apt|apartment|door|villa|floor|room|sector|lane|street|road|colony|nagar|extension|block|tower|cross)\b[^,.\n]{0,40}"
)
URL_KEY_RE = re.compile(r"([?&]key=)[^&\s]+")


def mask_pii(
    text: str,
    *,
    customer_name: str | None = None,
    phone: str | None = None,
    address_line1: str | None = None,
    pincode: str | None = None,
) -> str:
    """Mask known and pattern-matched PII from free text before LLM calls or logs."""
    out = text or ""
    if phone:
        digits = re.sub(r"\D", "", phone)
        if len(digits) >= 6:
            out = out.replace(phone, "[PHONE]")
            out = out.replace(digits, "[PHONE]")
            out = out.replace(digits[-10:], "[PHONE]")
    if customer_name and len(customer_name.strip()) >= 2:
        # Mask full name and each word token >= 3 chars (case-insensitive)
        full = customer_name.strip()
        out = re.sub(re.escape(full), "[NAME]", out, flags=re.IGNORECASE)
        for token in full.split():
            if len(token) >= 3:
                out = re.sub(rf"\b{re.escape(token)}\b", "[NAME]", out, flags=re.IGNORECASE)
    if address_line1 and len(address_line1.strip()) >= 4:
        out = re.sub(re.escape(address_line1.strip()), "[ADDRESS]", out, flags=re.IGNORECASE)
    if pincode and len(pincode.strip()) == 6:
        out = out.replace(pincode.strip(), "[PINCODE]")

    out = EMAIL_RE.sub("[EMAIL]", out)
    out = PHONE_RE.sub("[PHONE]", out)
    out = PINCODE_RE.sub("[PINCODE]", out)
    out = HOUSE_ADDR_RE.sub("[ADDRESS]", out)
    out = BEARER_RE.sub(r"\1[REDACTED]", out)
    out = URL_KEY_RE.sub(r"\1[REDACTED]", out)
    return out


class RedactingLogFilter(logging.Filter):
    """Strip phone numbers, emails, bearer tokens, and URL keys from all log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            redacted = mask_pii(msg)
            record.msg = redacted
            record.args = ()
        except Exception:
            pass
        return True


def configure_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    filt = RedactingLogFilter()
    for handler in root.handlers:
        if not any(isinstance(f, RedactingLogFilter) for f in handler.filters):
            handler.addFilter(filt)
    # Silence noisy httpx/httpcore request URL logging that could leak query keys
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
