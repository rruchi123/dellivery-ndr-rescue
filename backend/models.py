"""Relational data model for Dellivery NDR Rescue."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tms_api_key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    tms_api_key_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_eval_tenant: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    startup_cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OpsUser(Base):
    __tablename__ = "ops_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="agent", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BrandConfig(Base):
    __tablename__ = "brand_configs"
    __table_args__ = (UniqueConstraint("tenant_id", "brand", name="uq_tenant_brand"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    brand: Mapped[str] = mapped_column(String(100), nullable=False)
    tone: Mapped[str] = mapped_column(String(32), default="warm", nullable=False)  # warm|formal|concise
    allowed_actions: Mapped[list] = mapped_column(
        JSON, default=lambda: ["reattempt", "address_update", "prepaid", "rto"], nullable=False
    )
    languages: Mapped[list] = mapped_column(
        JSON, default=lambda: ["en", "hinglish", "hi", "ta"], nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class NDREvent(Base):
    __tablename__ = "ndr_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "ndr_id", name="uq_tenant_ndr_id"),
        Index("ix_ndr_tenant_awb", "tenant_id", "awb"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    ndr_id: Mapped[str] = mapped_column(String(64), nullable=False)
    awb: Mapped[str] = mapped_column(String(64), nullable=False)
    brand: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    courier_remark: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payment_mode: Mapped[str] = mapped_column(String(32), default="COD", nullable=False)
    cod_amount: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    customer_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    address_line1: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    address_city: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    address_pincode: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    items: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="poll", nullable=False)  # poll|webhook|sandbox|eval
    shipment_status: Mapped[str] = mapped_column(String(64), default="NDR", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("tenant_id", "awb", name="uq_conv_tenant_awb"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    ndr_event_id: Mapped[int] = mapped_column(ForeignKey("ndr_events.id", ondelete="CASCADE"), nullable=False, unique=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chat_token: Mapped[str] = mapped_column(String(96), unique=True, nullable=False, index=True)
    tms_key_override_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_eval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # State machine
    state: Mapped[str] = mapped_column(String(48), default="OPEN", nullable=False, index=True)
    # OPEN | AWAIT_DETAILS | AWAIT_CONFIRM | RESOLVED | RTO_CONFIRMED | OPTED_OUT | CLOSED_POLITELY | HANDED_TO_OPS | PENDING_WRITE
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False, index=True)
    # active | resolved | rto | opted_out | closed_politely | needs_attention | handed_to_ops
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False, index=True)
    language_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pending_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pending_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Controls & SLA
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    taken_over: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    taken_over_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    needs_attention: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_link: Mapped[str | None] = mapped_column(String(256), nullable=True)

    # Timestamps for metrics
    first_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    ndr_event: Mapped[NDREvent] = relationship("NDREvent")
    messages: Mapped[list[Message]] = relationship("Message", back_populates="conversation", order_by="Message.id")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # inbound | outbound
    sender: Mapped[str] = mapped_column(String(16), nullable=False)  # customer | agent | ops | system
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    meta: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    conversation: Mapped[Conversation] = relationship("Conversation", back_populates="messages")


class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    awb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    summary: Mapped[str] = mapped_column(String(256), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TMSOutbox(Base):
    __tablename__ = "tms_outbox"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbox_idempotency_key"),
        UniqueConstraint("conversation_id", "action", "payload_hash", name="uq_outbox_conv_action_payload"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    ndr_id: Mapped[str] = mapped_column(String(64), nullable=False)
    awb: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # reattempt|address|payment-mode|rto|opt-out
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    # pending | confirmed | unknown | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    response_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class LLMUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="ok", nullable=False)  # ok|rate_limited|error
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
