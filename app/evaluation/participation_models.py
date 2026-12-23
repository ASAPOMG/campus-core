"""Access-control history, separate from answers; contains no literal enrollment numbers."""
from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class EntryCampaign(Base):
    __tablename__ = 'edc_entry_campaigns'
    campaign_id: Mapped[int] = mapped_column(ForeignKey('evaluation_campaigns.id'),primary_key=True)
    key_check: Mapped[str] = mapped_column(String(64),nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean,nullable=False,default=False,server_default=text('false'))


class EntryGroup(Base):
    __tablename__ = 'edc_entry_groups'
    campaign_id: Mapped[int] = mapped_column(ForeignKey('edc_entry_campaigns.campaign_id'),primary_key=True)
    period_group_id: Mapped[int] = mapped_column(ForeignKey('period_groups.id'),primary_key=True)


class Participation(Base):
    __tablename__ = 'edc_participations'
    __table_args__ = (UniqueConstraint('campaign_id','fingerprint',name='uq_edc_participation_identity'),
                     CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'",name='ck_edc_fingerprint'))
    id: Mapped[int] = mapped_column(Integer,primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey('edc_entry_campaigns.campaign_id'),nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)


class ParticipationAttempt(Base):
    __tablename__ = 'edc_participation_attempts'
    __table_args__ = (Index('uq_edc_usable_attempt','participation_id',unique=True,postgresql_where=text('invalidated_at IS NULL')),)
    id: Mapped[int] = mapped_column(Integer,primary_key=True)
    participation_id: Mapped[int] = mapped_column(ForeignKey('edc_participations.id'),nullable=False)
    session_id: Mapped[int] = mapped_column(ForeignKey('evaluation_sessions.id'),unique=True,nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ParticipationAudit(Base):
    __tablename__ = 'edc_participation_audits'
    __table_args__ = (CheckConstraint("reason IN ('GROUP_CORRECTION','LOST_CAPABILITY','OPERATIVE_CORRECTION')",name='ck_edc_replacement_reason'),)
    id: Mapped[int] = mapped_column(Integer,primary_key=True)
    participation_id: Mapped[int] = mapped_column(ForeignKey('edc_participations.id'),nullable=False)
    operator_id: Mapped[int] = mapped_column(ForeignKey('users.id'),nullable=False)
    old_attempt_id: Mapped[int] = mapped_column(ForeignKey('edc_participation_attempts.id'),nullable=False)
    new_attempt_id: Mapped[int] = mapped_column(ForeignKey('edc_participation_attempts.id'),nullable=False)
    reason: Mapped[str] = mapped_column(String(32),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
