from datetime import date, datetime
from app.evaluation.subject_comment_models import SubjectComment

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from sqlalchemy import inspect

from app.core.database import Base


class AcademicPeriod(Base):
    __tablename__ = "academic_periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    start_date: Mapped[date] = mapped_column(nullable=False)
    end_date: Mapped[date] = mapped_column(nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    period_groups: Mapped[list["PeriodGroup"]] = relationship(back_populates="period")
    evaluation_campaigns: Mapped[list["EvaluationCampaign"]] = relationship(back_populates="period")


class Career(Base):
    __tablename__ = "careers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    acronym: Mapped[str] = mapped_column(String(32), nullable=False)
    academic_period_type: Mapped[str] = mapped_column(String(20), default="CUATRIMESTRAL")
    total_levels: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    groups: Mapped[list["Group"]] = relationship(back_populates="career")
    study_plans: Mapped[list["StudyPlan"]] = relationship(back_populates="career")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (
        UniqueConstraint("career_id", "level_number", "shift", "section_code", name="uq_groups_career_level_shift_section"),
        CheckConstraint("section_code IN ('', 'UNO', 'DOS', 'TRES')", name="ck_groups_section_code"),
        CheckConstraint("level_number >= 1", name="ck_groups_level_number"),
        CheckConstraint("shift IN ('TM', 'TV', 'TS')", name="ck_groups_shift"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    career_id: Mapped[int] = mapped_column(ForeignKey("careers.id"), nullable=False)
    level_number: Mapped[int] = mapped_column(Integer, nullable=False)
    shift: Mapped[str] = mapped_column(String(2), nullable=False)
    section_code: Mapped[str] = mapped_column(String(4), nullable=False, default="", server_default="")
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    career: Mapped[Career] = relationship(back_populates="groups")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    period_groups: Mapped[list["PeriodGroup"]] = relationship(back_populates="group")


class PeriodGroup(Base):
    __tablename__ = "period_groups"
    __table_args__ = (
        UniqueConstraint("period_id", "group_id", name="uq_period_groups_period_group"),
        CheckConstraint(
            "student_count IS NULL OR student_count >= 0",
            name="ck_period_groups_student_count",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("academic_periods.id"), nullable=False)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), nullable=False)
    # Matrícula no confirmada se representa como NULL, no como un cero institucional.
    student_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    period: Mapped[AcademicPeriod] = relationship(back_populates="period_groups")
    group: Mapped[Group] = relationship(back_populates="period_groups")
    academic_assignments: Mapped[list["AcademicAssignment"]] = relationship(
        back_populates="period_group"
    )
    evaluation_sessions: Mapped[list["EvaluationSession"]] = relationship(back_populates="period_group")


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    study_plan_subjects: Mapped[list["StudyPlanSubject"]] = relationship(back_populates="subject")
    academic_assignments: Mapped[list["AcademicAssignment"]] = relationship(back_populates="subject")


class StudyPlan(Base):
    __tablename__ = "study_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    career_id: Mapped[int] = mapped_column(ForeignKey("careers.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    career: Mapped[Career] = relationship(back_populates="study_plans")
    subjects: Mapped[list["StudyPlanSubject"]] = relationship(
        back_populates="study_plan", cascade="all, delete-orphan"
    )


class StudyPlanSubject(Base):
    __tablename__ = "study_plan_subjects"
    __table_args__ = (
        UniqueConstraint(
            "study_plan_id",
            "subject_id",
            "level_number",
            name="uq_study_plan_subject_level",
        ),
        UniqueConstraint(
            "study_plan_id",
            "level_number",
            "display_order",
            name="uq_study_plan_level_display_order",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_plan_id: Mapped[int] = mapped_column(ForeignKey("study_plans.id"), nullable=False)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    level_number: Mapped[int] = mapped_column(Integer, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    study_plan: Mapped[StudyPlan] = relationship(back_populates="subjects")
    subject: Mapped[Subject] = relationship(back_populates="study_plan_subjects")


class Teacher(Base):
    __tablename__ = "teachers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160), unique=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    academic_assignments: Mapped[list["AcademicAssignment"]] = relationship(back_populates="teacher")


class AcademicAssignment(Base):
    __tablename__ = "academic_assignments"
    __table_args__ = (
        UniqueConstraint(
            "period_group_id",
            "subject_id",
            name="uq_academic_assignments_period_group_subject",
        ),
        CheckConstraint(
            "weekly_hours IS NULL OR weekly_hours > 0",
            name="ck_academic_assignments_weekly_hours",
        ),
        UniqueConstraint("id", "period_group_id", name="uq_academic_assignment_period_group"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period_group_id: Mapped[int] = mapped_column(ForeignKey("period_groups.id"), nullable=False)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"), nullable=True)
    weekly_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    period_group: Mapped[PeriodGroup] = relationship(back_populates="academic_assignments")
    subject: Mapped[Subject] = relationship(back_populates="academic_assignments")
    teacher: Mapped[Teacher | None] = relationship(back_populates="academic_assignments")
    evaluation_responses: Mapped[list["EvaluationResponse"]] = relationship(
        back_populates="academic_assignment",
        foreign_keys="EvaluationResponse.academic_assignment_id",
    )


class EvaluationCampaign(Base):
    __tablename__ = "evaluation_campaigns"
    __table_args__ = (
        CheckConstraint("starts_at < ends_at", name="ck_evaluation_campaigns_dates"),
        CheckConstraint(
            "status IN ('DRAFT', 'OPEN', 'CLOSED')",
            name="ck_evaluation_campaigns_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("academic_periods.id"), nullable=False)
    instrument_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluation_instrument_versions.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    period: Mapped[AcademicPeriod] = relationship(back_populates="evaluation_campaigns")
    instrument_version: Mapped["EvaluationInstrumentVersion | None"] = relationship(
        back_populates="campaigns"
    )
    sessions: Mapped[list["EvaluationSession"]] = relationship(back_populates="campaign")


class EvaluationSession(Base):
    __tablename__ = "evaluation_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_evaluation_sessions_token_hash"),
        UniqueConstraint("id", "period_group_id", name="uq_evaluation_session_period_group"),
        CheckConstraint(
            "status IN ('PREPARED', 'IN_PROGRESS', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name="ck_evaluation_sessions_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("evaluation_campaigns.id"), nullable=False)
    period_group_id: Mapped[int] = mapped_column(ForeignKey("period_groups.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PREPARED")
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    campaign: Mapped[EvaluationCampaign] = relationship(back_populates="sessions")
    period_group: Mapped[PeriodGroup] = relationship(back_populates="evaluation_sessions")
    responses: Mapped[list["EvaluationResponse"]] = relationship(
        back_populates="session", foreign_keys="EvaluationResponse.evaluation_session_id"
    )


class EvaluationResponse(Base):
    """One anonymous assignment-level response within a session snapshot."""

    __tablename__ = "evaluation_responses"
    __table_args__ = (
        UniqueConstraint(
            "evaluation_session_id",
            "academic_assignment_id",
            name="uq_evaluation_response_session_assignment",
        ),
        CheckConstraint(
            "completed_at IS NULL OR started_at IS NOT NULL",
            name="ck_evaluation_response_completion_started",
        ),
        ForeignKeyConstraint(
            ["evaluation_session_id", "period_group_id"],
            ["evaluation_sessions.id", "evaluation_sessions.period_group_id"],
            name="fk_evaluation_response_session_period_group",
        ),
        ForeignKeyConstraint(
            ["academic_assignment_id", "period_group_id"],
            ["academic_assignments.id", "academic_assignments.period_group_id"],
            name="fk_evaluation_response_assignment_period_group",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_session_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_sessions.id", ondelete="RESTRICT"), nullable=False
    )
    academic_assignment_id: Mapped[int] = mapped_column(
        ForeignKey("academic_assignments.id", ondelete="RESTRICT"), nullable=False
    )
    # Redundant by design: composite FKs enforce that session and assignment share this scope.
    period_group_id: Mapped[int] = mapped_column(ForeignKey("period_groups.id"), nullable=False)
    instrument_version_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_instrument_versions.id", ondelete="RESTRICT"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    session: Mapped[EvaluationSession] = relationship(
        back_populates="responses", foreign_keys=[evaluation_session_id]
    )
    academic_assignment: Mapped[AcademicAssignment] = relationship(
        back_populates="evaluation_responses", foreign_keys=[academic_assignment_id]
    )
    instrument_version: Mapped["EvaluationInstrumentVersion"] = relationship()
    answers: Mapped[list["EvaluationAnswer"]] = relationship(
        back_populates="response", cascade="all, delete-orphan"
    )
    subject_comment: Mapped["SubjectComment | None"] = relationship(uselist=False)


class EvaluationAnswer(Base):
    __tablename__ = "evaluation_answers"
    __table_args__ = (
        UniqueConstraint(
            "evaluation_response_id", "question_id", name="uq_evaluation_answer_response_question"
        ),
        CheckConstraint(
            "NOT (scale_option_id IS NOT NULL AND text_value IS NOT NULL)",
            name="ck_evaluation_answer_single_value",
        ),
        CheckConstraint(
            "text_value IS NULL OR char_length(text_value) <= 2000",
            name="ck_evaluation_answer_text_length",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_response_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_responses.id", ondelete="RESTRICT"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_questions.id", ondelete="RESTRICT"), nullable=False
    )
    scale_option_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluation_scale_options.id", ondelete="RESTRICT"), nullable=True
    )
    text_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    response: Mapped[EvaluationResponse] = relationship(back_populates="answers")
    question: Mapped["EvaluationQuestion"] = relationship()
    scale_option: Mapped["EvaluationScaleOption | None"] = relationship()


class EvaluationInstrument(Base):
    __tablename__ = "evaluation_instruments"
    __table_args__ = (CheckConstraint("contract_code IN ('GENERIC_V1', 'EDC_NATIVE_1_10_V1')",
        name="ck_evaluation_instrument_contract"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    contract_code: Mapped[str] = mapped_column(String(32), nullable=False,
        default="GENERIC_V1", server_default="GENERIC_V1")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    versions: Mapped[list["EvaluationInstrumentVersion"]] = relationship(
        back_populates="instrument", cascade="all, delete-orphan"
    )

    @validates("contract_code")
    def immutable_contract(self, key, value):
        if value not in {"GENERIC_V1", "EDC_NATIVE_1_10_V1"}:
            raise ValueError("Contrato de instrumento no admitido.")
        if inspect(self).persistent and self.contract_code != value:
            raise ValueError("El contrato del instrumento es inmutable.")
        return value


class EvaluationInstrumentVersion(Base):
    __tablename__ = "evaluation_instrument_versions"
    __table_args__ = (
        UniqueConstraint("instrument_id", "version_number", name="uq_evaluation_instrument_version"),
        UniqueConstraint("id", "instrument_id", name="uq_evaluation_version_instrument"),
        CheckConstraint(
            "status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')",
            name="ck_evaluation_instrument_versions_status",
        ),
        CheckConstraint("version_number >= 1", name="ck_evaluation_instrument_versions_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_instruments.id", ondelete="RESTRICT"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    instrument: Mapped[EvaluationInstrument] = relationship(back_populates="versions")
    dimensions: Mapped[list["EvaluationDimension"]] = relationship(
        back_populates="instrument_version", cascade="all, delete-orphan"
    )
    scales: Mapped[list["EvaluationScale"]] = relationship(
        back_populates="instrument_version", cascade="all, delete-orphan"
    )
    questions: Mapped[list["EvaluationQuestion"]] = relationship(
        back_populates="instrument_version", cascade="all, delete-orphan"
    )
    campaigns: Mapped[list[EvaluationCampaign]] = relationship(back_populates="instrument_version")

    @validates("instrument_id")
    def immutable_instrument(self, key, value):
        if inspect(self).persistent and self.instrument_id != value:
            raise ValueError("Una versión no puede cambiar de instrumento.")
        return value


class EvaluationDimension(Base):
    __tablename__ = "evaluation_dimensions"
    __table_args__ = (
        UniqueConstraint("instrument_version_id", "display_order", name="uq_evaluation_dimension_order"),
        UniqueConstraint("id", "instrument_version_id", name="uq_evaluation_dimension_version"),
        CheckConstraint("display_order >= 1", name="ck_evaluation_dimension_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_version_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_instrument_versions.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    instrument_version: Mapped[EvaluationInstrumentVersion] = relationship(back_populates="dimensions")


class EvaluationScale(Base):
    __tablename__ = "evaluation_scales"
    __table_args__ = (
        UniqueConstraint("instrument_version_id", "name", name="uq_evaluation_scale_name"),
        UniqueConstraint("id", "instrument_version_id", name="uq_evaluation_scale_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_version_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_instrument_versions.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    instrument_version: Mapped[EvaluationInstrumentVersion] = relationship(back_populates="scales")
    options: Mapped[list["EvaluationScaleOption"]] = relationship(
        back_populates="scale", cascade="all, delete-orphan"
    )


class EvaluationScaleOption(Base):
    __tablename__ = "evaluation_scale_options"
    __table_args__ = (
        UniqueConstraint("scale_id", "display_order", name="uq_evaluation_scale_option_order"),
        CheckConstraint("display_order >= 1", name="ck_evaluation_scale_option_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scale_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_scales.id", ondelete="RESTRICT"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    numeric_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    scale: Mapped[EvaluationScale] = relationship(back_populates="options")


class EvaluationQuestion(Base):
    __tablename__ = "evaluation_questions"
    __table_args__ = (
        UniqueConstraint("instrument_version_id", "display_order", name="uq_evaluation_question_order"),
        CheckConstraint("display_order >= 1", name="ck_evaluation_question_order"),
        CheckConstraint(
            "question_type IN ('SCALE', 'OPEN_TEXT')",
            name="ck_evaluation_question_type",
        ),
        CheckConstraint(
            "(question_type = 'SCALE' AND scale_id IS NOT NULL) OR "
            "(question_type = 'OPEN_TEXT' AND scale_id IS NULL)",
            name="ck_evaluation_question_scale_type",
        ),
        ForeignKeyConstraint(
            ["dimension_id", "instrument_version_id"],
            ["evaluation_dimensions.id", "evaluation_dimensions.instrument_version_id"],
            name="fk_evaluation_question_dimension_version",
        ),
        ForeignKeyConstraint(
            ["scale_id", "instrument_version_id"],
            ["evaluation_scales.id", "evaluation_scales.instrument_version_id"],
            name="fk_evaluation_question_scale_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_version_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_instrument_versions.id", ondelete="RESTRICT"), nullable=False
    )
    dimension_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(20), nullable=False)
    scale_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    instrument_version: Mapped[EvaluationInstrumentVersion] = relationship(back_populates="questions")
