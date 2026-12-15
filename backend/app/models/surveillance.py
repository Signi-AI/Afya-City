from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.auth import User
    from app.models.facility import Facility
    from app.models.governance import AICallLog


class Alert(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("scope IN ('facility', 'city')", name="valid_alert_scope"),
        CheckConstraint(
            "status IN ('open', 'reviewed', 'dispatched', 'dismissed')",
            name="valid_alert_status",
        ),
        CheckConstraint(
            "classification IS NULL OR classification IN ('useful', 'false_alarm')",
            name="valid_alert_classification",
        ),
        CheckConstraint(
            "action_taken IS NULL OR action_taken IN "
            "('prescribing_review', 'infection_control', 'none', 'other')",
            name="valid_alert_action_taken",
        ),
        CheckConstraint(
            "current_isolates_n >= 0 AND current_resistant_n >= 0",
            name="non_negative_current_counts",
        ),
        CheckConstraint(
            "baseline_isolates_n >= 0 AND baseline_resistant_n >= 0",
            name="non_negative_baseline_counts",
        ),
    )

    report_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="amr_culture",
        server_default=text("'amr_culture'"),
        index=True,
    )
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    facility_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("facilities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    organism_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    antibiotic_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    detector_name: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="wilson_4w_vs_12w",
        server_default=text("'wilson_4w_vs_12w'"),
    )
    window_start: Mapped[date] = mapped_column(Date, nullable=False)
    window_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    baseline_start: Mapped[date] = mapped_column(Date, nullable=False)
    baseline_end: Mapped[date] = mapped_column(Date, nullable=False)
    current_isolates_n: Mapped[int] = mapped_column(Integer, nullable=False)
    current_resistant_n: Mapped[int] = mapped_column(Integer, nullable=False)
    current_resistance_rate: Mapped[float] = mapped_column(Float, nullable=False)
    current_ci_lower: Mapped[float] = mapped_column(Float, nullable=False)
    current_ci_upper: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_isolates_n: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_resistant_n: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_resistance_rate: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_ci_lower: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_ci_upper: Mapped[float] = mapped_column(Float, nullable=False)
    affected_facility_ids_json: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    draft_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="open",
        server_default=text("'open'"),
        index=True,
    )
    classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action_taken: Mapped[str | None] = mapped_column(String(32), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    facility: Mapped[Facility | None] = relationship("Facility", back_populates="alerts")
    reviewed_by: Mapped[User | None] = relationship("User")
    resident_messages: Mapped[list[ResidentMessage]] = relationship(
        "ResidentMessage",
        back_populates="alert",
    )
    ai_call_logs: Mapped[list[AICallLog]] = relationship("AICallLog", back_populates="alert")


class ResidentMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    # Schema-only placeholder for post-pilot localized messaging; no UI or API in pilot.
    __tablename__ = "resident_messages"

    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alerts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    language_code: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    message_body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="draft",
        server_default=text("'draft'"),
    )

    alert: Mapped[Alert | None] = relationship("Alert", back_populates="resident_messages")
