"""Aggregate-only reads: never load answer text, tokens or individual sessions."""
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.admin.models import (
    AcademicAssignment, EvaluationAnswer, EvaluationCampaign, EvaluationInstrumentVersion,
    EvaluationQuestion, EvaluationResponse, EvaluationScale, EvaluationScaleOption,
    EvaluationSession, Group, PeriodGroup, Subject, Teacher,
)
from app.evaluation.service import EvaluationError


def completed_blocks(*conditions):
    """Common facts; count these before joining any questions or answers."""
    return select(
        EvaluationResponse.id.label("block_id"),
        EvaluationResponse.evaluation_session_id.label("session_id"),
        EvaluationResponse.academic_assignment_id.label("assignment_id"),
        EvaluationResponse.instrument_version_id.label("version_id"),
        EvaluationSession.campaign_id,
    ).join(EvaluationSession, EvaluationSession.id == EvaluationResponse.evaluation_session_id).join(
        AcademicAssignment, AcademicAssignment.id == EvaluationResponse.academic_assignment_id
    ).where(
        EvaluationSession.status == "COMPLETED", EvaluationResponse.completed_at.is_not(None),
        EvaluationResponse.period_group_id == EvaluationSession.period_group_id,
        AcademicAssignment.period_group_id == EvaluationResponse.period_group_id,
        *conditions,
    ).cte("completed_blocks")


def valid_numbers(blocks):
    """Only numeric projections; never fetch answer text or individual capabilities."""
    return select(
        blocks.c.assignment_id, blocks.c.version_id, blocks.c.campaign_id,
        EvaluationQuestion.id.label("question_id"), EvaluationScaleOption.numeric_value.label("value"),
    ).select_from(blocks).join(EvaluationAnswer, EvaluationAnswer.evaluation_response_id == blocks.c.block_id).join(
        EvaluationQuestion, EvaluationQuestion.id == EvaluationAnswer.question_id
    ).join(EvaluationScaleOption, EvaluationScaleOption.id == EvaluationAnswer.scale_option_id).join(
        EvaluationScale, EvaluationScale.id == EvaluationQuestion.scale_id
    ).where(
        EvaluationQuestion.instrument_version_id == blocks.c.version_id,
        EvaluationScale.instrument_version_id == blocks.c.version_id,
        EvaluationQuestion.question_type == "SCALE", EvaluationQuestion.is_active.is_(True),
        EvaluationScaleOption.scale_id == EvaluationQuestion.scale_id,
        EvaluationScaleOption.is_active.is_(True), EvaluationScaleOption.numeric_value.is_not(None),
    ).cte("valid_numbers")


def result_choices(db: Session, campaign_id: int | None):
    campaigns = db.execute(select(EvaluationCampaign.id, EvaluationCampaign.name)
                           .order_by(EvaluationCampaign.id.desc())).all()
    campaign = db.get(EvaluationCampaign, campaign_id) if campaign_id else None
    if campaign is None:
        return campaigns, [], []
    groups = db.execute(select(PeriodGroup.id, Group.code).join(Group, Group.id == PeriodGroup.group_id)
                        .where(PeriodGroup.period_id == campaign.period_id).order_by(Group.code)).all()
    used_versions = select(EvaluationResponse.instrument_version_id).join(
        EvaluationSession, EvaluationSession.id == EvaluationResponse.evaluation_session_id
    ).where(EvaluationSession.campaign_id == campaign.id)
    versions = db.execute(select(EvaluationInstrumentVersion.id, EvaluationInstrumentVersion.version_number)
                          .where((EvaluationInstrumentVersion.id == campaign.instrument_version_id)
                                 | EvaluationInstrumentVersion.id.in_(used_versions))
                          .order_by(EvaluationInstrumentVersion.id)).all()
    return campaigns, groups, versions


def aggregate_results(db: Session, campaign_id: int, period_group_id: int, version_id: int) -> dict:
    campaign = db.get(EvaluationCampaign, campaign_id)
    group = db.get(PeriodGroup, period_group_id)
    version = db.get(EvaluationInstrumentVersion, version_id)
    if campaign is None or group is None or version is None or group.period_id != campaign.period_id:
        raise EvaluationError(["Selecciona una campaña, grupo y versión relacionados."])
    version_in_group = db.scalar(select(EvaluationResponse.id).join(
        EvaluationSession, EvaluationSession.id == EvaluationResponse.evaluation_session_id
    ).where(EvaluationSession.campaign_id == campaign_id,
            EvaluationSession.period_group_id == period_group_id,
            EvaluationResponse.instrument_version_id == version_id).limit(1))
    if campaign.instrument_version_id != version_id and version_in_group is None:
        raise EvaluationError(["La versión no pertenece a esta campaña y grupo."])

    # Count blocks before joining answers, so five questions never multiply the total.
    blocks = completed_blocks(
        EvaluationSession.campaign_id == campaign_id,
        EvaluationSession.period_group_id == period_group_id,
        EvaluationSession.status == "COMPLETED",
        EvaluationResponse.completed_at.is_not(None),
        EvaluationResponse.period_group_id == period_group_id,
        AcademicAssignment.period_group_id == period_group_id,
        EvaluationResponse.instrument_version_id == version_id,
    )
    totals = db.execute(select(func.count(func.distinct(blocks.c.session_id)), func.count())
                        .select_from(blocks)).one()
    assignment_counts = select(blocks.c.assignment_id, func.count().label("completed_blocks"))\
        .group_by(blocks.c.assignment_id).subquery()
    numeric = valid_numbers(blocks)
    numbers = select(numeric.c.assignment_id, numeric.c.question_id,
                     func.count().label("denominator"), func.avg(numeric.c.value).label("average"))\
        .group_by(numeric.c.assignment_id, numeric.c.question_id).subquery()
    rows = db.execute(select(
        Teacher.full_name.label("teacher"), Subject.name.label("subject"),
        assignment_counts.c.completed_blocks, EvaluationQuestion.display_order,
        EvaluationQuestion.text.label("question"), EvaluationScale.name.label("scale"),
        func.coalesce(numbers.c.denominator, 0).label("denominator"), numbers.c.average,
    ).select_from(assignment_counts).join(
        AcademicAssignment, AcademicAssignment.id == assignment_counts.c.assignment_id
    ).join(Teacher, Teacher.id == AcademicAssignment.teacher_id).join(Subject, Subject.id == AcademicAssignment.subject_id).join(
        EvaluationQuestion, and_(EvaluationQuestion.instrument_version_id == version_id,
                                 EvaluationQuestion.question_type == "SCALE", EvaluationQuestion.is_active.is_(True))
    ).join(EvaluationScale, and_(EvaluationScale.id == EvaluationQuestion.scale_id,
                                EvaluationScale.instrument_version_id == version_id)).outerjoin(numbers, and_(
        numbers.c.assignment_id == assignment_counts.c.assignment_id, numbers.c.question_id == EvaluationQuestion.id,
    )).order_by(Teacher.full_name, Subject.name, AcademicAssignment.id, EvaluationQuestion.display_order, EvaluationQuestion.id)).mappings().all()
    scales = db.execute(select(EvaluationScale.name, EvaluationScaleOption.label, EvaluationScaleOption.numeric_value)
                        .join(EvaluationScaleOption, EvaluationScaleOption.scale_id == EvaluationScale.id)
                        .where(EvaluationScale.instrument_version_id == version_id, EvaluationScaleOption.is_active.is_(True))
                        .order_by(EvaluationScale.id, EvaluationScaleOption.display_order)).all()
    return {"campaign": campaign.name, "group": group.group.code, "version": version.version_number,
            "completed_sessions": totals[0], "completed_blocks": totals[1], "rows": rows, "scales": scales}
