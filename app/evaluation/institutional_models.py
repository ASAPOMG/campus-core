"""Opt-in EDC extensions. No student identifiers or administrative comment reader."""
from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Coordinator(Base):
    __tablename__ = "edc_coordinators"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(180), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CoordinatorCoverage(Base):
    __tablename__ = "edc_coordinator_coverages"
    __table_args__ = (
        CheckConstraint("(scope = 'LEGACY_CAREER' AND career_id IS NOT NULL AND period_id IS NOT NULL AND period_group_id IS NULL) OR (scope = 'GROUP' AND period_group_id IS NOT NULL AND career_id IS NULL AND period_id IS NULL)", name="ck_edc_coverage_scope"),
        Index("uq_edc_active_group_coverage", "period_group_id", unique=True, postgresql_where=text("is_active AND scope = 'GROUP'")),
        Index("uq_edc_active_legacy_coverage", "coordinator_id", "career_id", "period_id", unique=True, postgresql_where=text("is_active AND scope = 'LEGACY_CAREER'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    coordinator_id: Mapped[int] = mapped_column(ForeignKey("edc_coordinators.id"), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="LEGACY_CAREER", server_default="LEGACY_CAREER")
    career_id: Mapped[int | None] = mapped_column(ForeignKey("careers.id"))
    period_id: Mapped[int | None] = mapped_column(ForeignKey("academic_periods.id"))
    period_group_id: Mapped[int | None] = mapped_column(ForeignKey("period_groups.id", ondelete="RESTRICT"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class InstrumentProposal(Base):
    __tablename__ = "edc_instrument_proposals"
    version_id: Mapped[int] = mapped_column(ForeignKey("evaluation_instrument_versions.id"), primary_key=True)
    ratified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    required_decision: Mapped[bool | None] = mapped_column(Boolean)


class CampaignExtension(Base):
    __tablename__ = "edc_campaign_extensions"
    __table_args__ = (CheckConstraint("coordinator_scope IN ('LEGACY_CAREER', 'GROUP')", name="ck_edc_campaign_coordinator_scope"),)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("evaluation_campaigns.id"), primary_key=True)
    coordinator_version_id: Mapped[int | None] = mapped_column(ForeignKey("evaluation_instrument_versions.id"))
    coordinator_scope: Mapped[str] = mapped_column(String(20), nullable=False, default="LEGACY_CAREER", server_default="LEGACY_CAREER")
    comment_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class SessionExtension(Base):
    __tablename__ = "edc_session_extensions"
    __table_args__ = (CheckConstraint("comment IS NULL OR char_length(comment) <= 500", name="ck_edc_comment_length"),)
    session_id: Mapped[int] = mapped_column(ForeignKey("evaluation_sessions.id"), primary_key=True)
    comment_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)


class CoordinatorResponse(Base):
    __tablename__ = "edc_coordinator_responses"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("evaluation_sessions.id"), unique=True, nullable=False)
    coverage_id: Mapped[int] = mapped_column(ForeignKey("edc_coordinator_coverages.id"), nullable=False)
    coordinator_id: Mapped[int] = mapped_column(ForeignKey("edc_coordinators.id"), nullable=False)
    instrument_version_id: Mapped[int] = mapped_column(ForeignKey("evaluation_instrument_versions.id"), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CoordinatorAnswer(Base):
    __tablename__ = "edc_coordinator_answers"
    __table_args__ = (UniqueConstraint("response_id", "question_id", name="uq_edc_coordinator_answer"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    response_id: Mapped[int] = mapped_column(ForeignKey("edc_coordinator_responses.id"), nullable=False)
    question_id: Mapped[int] = mapped_column(ForeignKey("evaluation_questions.id"), nullable=False)
    scale_option_id: Mapped[int] = mapped_column(ForeignKey("evaluation_scale_options.id"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class CoordinatorCoverageAudit(Base):
    __tablename__ = "edc_coordinator_coverage_audits"
    __table_args__ = (
        CheckConstraint("action IN ('CREATE', 'REPLACE', 'DEACTIVATE')", name="ck_edc_coverage_audit_action"),
        CheckConstraint("char_length(btrim(reason)) BETWEEN 1 AND 500", name="ck_edc_coverage_audit_reason"),
        CheckConstraint("(action = 'CREATE' AND old_coverage_id IS NULL AND new_coverage_id IS NOT NULL) OR (action = 'REPLACE' AND old_coverage_id IS NOT NULL AND new_coverage_id IS NOT NULL) OR (action = 'DEACTIVATE' AND old_coverage_id IS NOT NULL AND new_coverage_id IS NULL)", name="ck_edc_coverage_audit_links"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    old_coverage_id: Mapped[int | None] = mapped_column(ForeignKey("edc_coordinator_coverages.id", ondelete="RESTRICT"))
    new_coverage_id: Mapped[int | None] = mapped_column(ForeignKey("edc_coordinator_coverages.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
