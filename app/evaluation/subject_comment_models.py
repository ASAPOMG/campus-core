"""Additive, opt-in subject comments; no migration of existing sessions."""
from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class SubjectCommentCampaign(Base):
    __tablename__ = 'edc_subject_comment_campaigns'
    campaign_id: Mapped[int] = mapped_column(ForeignKey('evaluation_campaigns.id', ondelete='RESTRICT'), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text('false'))
    form_contract: Mapped[str] = mapped_column(String(40), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(60), nullable=False)
    notice_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class SubjectCommentSession(Base):
    __tablename__ = 'edc_subject_comment_sessions'
    __table_args__ = (CheckConstraint('char_length(notice_text) <= 4000', name='ck_subject_notice_length'),)
    session_id: Mapped[int] = mapped_column(ForeignKey('evaluation_sessions.id', ondelete='RESTRICT'), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    form_contract: Mapped[str] = mapped_column(String(40), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(60), nullable=False)
    notice_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    notice_text: Mapped[str] = mapped_column(Text, nullable=False)


class SubjectComment(Base):
    __tablename__ = 'edc_subject_comments'
    __table_args__ = (
        CheckConstraint('comment IS NULL OR char_length(comment) <= 500', name='ck_subject_comment_length'),
        CheckConstraint('revision >= 0', name='ck_subject_comment_revision'),
        CheckConstraint("jsonb_typeof(context_snapshot) = 'object'", name='ck_subject_context_object'),
    )
    response_id: Mapped[int] = mapped_column(ForeignKey('evaluation_responses.id', ondelete='RESTRICT'), primary_key=True)
    context_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text('0'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
