"""Structural history guards shared by routes and maintenance commands.

Labels and plans remain live catalog data. No historic snapshots are rebuilt.
"""
from sqlalchemy import select
from fastapi import HTTPException

from app.admin.models import AcademicAssignment, EvaluationResponse, EvaluationSession, Group, PeriodGroup


class AcademicHistoryConflict(ValueError):
    pass


def assignment_referenced(db, assignment_id):
    return db.scalar(select(EvaluationResponse.id).where(
        EvaluationResponse.academic_assignment_id == assignment_id).limit(1)) is not None


def protect_period_group(db, period_group, *, period_id, group_id):
    if (period_id, group_id) == (period_group.period_id, period_group.group_id):
        return
    referenced = db.scalar(select(EvaluationSession.id).where(
        EvaluationSession.period_group_id == period_group.id).limit(1))
    assignment = db.scalar(select(EvaluationResponse.id).where(
        EvaluationResponse.period_group_id == period_group.id).limit(1))
    if referenced is not None or assignment is not None:
        raise AcademicHistoryConflict("No puedes reasignar el periodo o grupo de una operación con sesiones de evaluación.")


def protect_group(db, group, *, career_id, level_number, shift, code, section_code=None):
    section = group.section_code if section_code is None else section_code
    if (career_id, level_number, shift, code, section) == (group.career_id, group.level_number, group.shift, group.code, group.section_code):
        return
    evaluated = db.scalar(select(EvaluationSession.id).join(PeriodGroup).where(
        PeriodGroup.group_id == group.id).limit(1))
    if evaluated is not None:
        raise AcademicHistoryConflict("No puedes reasignar carrera, nivel, turno o código de un grupo con sesiones de evaluación.")


def protect_career(db, career, *, academic_period_type, total_levels):
    if (academic_period_type, total_levels) == (career.academic_period_type, career.total_levels):
        return
    evaluated = db.scalar(select(EvaluationSession.id).join(PeriodGroup).join(Group).where(
        Group.career_id == career.id).limit(1))
    if evaluated is not None:
        raise AcademicHistoryConflict("No puedes cambiar la estructura académica de una carrera con grupos evaluados.")


def http_history_guard(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except AcademicHistoryConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
