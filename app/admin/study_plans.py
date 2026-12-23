from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.models import Career, StudyPlan, StudyPlanSubject, Subject
from app.admin.subjects import normalize_spaces


class StudyPlanValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def period_term(career: Career) -> str:
    return "Semestre" if career.academic_period_type == "SEMESTRAL" else "Cuatrimestre"


def get_active_study_plan(db: Session, career_id: int) -> StudyPlan | None:
    return db.scalar(
        select(StudyPlan).where(StudyPlan.career_id == career_id, StudyPlan.is_active.is_(True))
    )


def validate_study_plan_name(db: Session, career_id: int, name: str) -> str:
    clean_name = normalize_spaces(name)
    errors: list[str] = []
    if not clean_name:
        errors.append("El nombre del plan es obligatorio.")
    elif db.scalar(
        select(StudyPlan.id).where(
            StudyPlan.career_id == career_id,
            func.lower(StudyPlan.name) == clean_name.casefold(),
        )
    ) is not None:
        errors.append("Ya existe un plan con ese nombre para esta carrera.")
    if errors:
        raise StudyPlanValidationError(errors)
    return clean_name


def validate_plan_subject(
    db: Session,
    career: Career,
    study_plan: StudyPlan,
    subject_id: int,
    level_number: str,
    assignment_id: int | None = None,
) -> tuple[Subject, int]:
    errors: list[str] = []
    subject = db.get(Subject, subject_id)
    if subject is None or not subject.is_active:
        errors.append("Selecciona una materia activa válida.")

    try:
        clean_level_number = int(level_number)
    except ValueError:
        clean_level_number = 0
    if not 1 <= clean_level_number <= career.total_levels:
        errors.append(f"El nivel debe estar entre 1 y {career.total_levels}.")

    if subject is not None and clean_level_number:
        duplicate_query = select(StudyPlanSubject.id).where(
            StudyPlanSubject.study_plan_id == study_plan.id,
            StudyPlanSubject.subject_id == subject.id,
            StudyPlanSubject.level_number == clean_level_number,
        )
        if assignment_id is not None:
            duplicate_query = duplicate_query.where(StudyPlanSubject.id != assignment_id)
        if db.scalar(duplicate_query) is not None:
            errors.append("La materia ya está registrada en ese nivel del plan.")

    if errors:
        raise StudyPlanValidationError(errors)
    return subject, clean_level_number


def next_display_order(db: Session, study_plan_id: int, level_number: int) -> int:
    last_order = db.scalar(
        select(func.max(StudyPlanSubject.display_order)).where(
            StudyPlanSubject.study_plan_id == study_plan_id,
            StudyPlanSubject.level_number == level_number,
        )
    )
    return (last_order or 0) + 1


def group_plan_subjects(study_plan: StudyPlan, total_levels: int) -> dict[int, list[StudyPlanSubject]]:
    grouped: dict[int, list[StudyPlanSubject]] = defaultdict(list)
    for assignment in sorted(study_plan.subjects, key=lambda item: (item.level_number, item.display_order)):
        grouped[assignment.level_number].append(assignment)
    return {level: grouped[level] for level in range(1, total_levels + 1)}
