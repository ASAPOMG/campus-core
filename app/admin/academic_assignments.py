from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from app.core.academic_locks import academic_gate
from app.core.permissions import require_grants
from app.admin.academic_protection import assignment_referenced

from app.admin.models import (
    AcademicAssignment,
    AcademicPeriod,
    PeriodGroup,
    StudyPlan,
    StudyPlanSubject,
    Subject,
    Teacher,
)


class AcademicAssignmentError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


@dataclass
class LoadSummary:
    expected_subjects: int
    prepared_subjects: int
    active_subjects: int
    assigned_subjects: int
    pending_subjects: int
    inactive_subjects: int
    weekly_hours: int

    @property
    def is_complete(self) -> bool:
        return (
            self.expected_subjects > 0
            and self.active_subjects == self.expected_subjects
            and self.assigned_subjects == self.expected_subjects
        )


def assignment_status(assignment: AcademicAssignment) -> str:
    if not assignment.is_active:
        return "Inactiva"
    if assignment.teacher_id is not None and assignment.weekly_hours is not None:
        return "Asignada"
    return "Pendiente"


def get_active_plan_level_subjects(db: Session, period_group: PeriodGroup) -> list[StudyPlanSubject]:
    career = period_group.group.career
    study_plan = db.scalar(
        select(StudyPlan)
        .options(selectinload(StudyPlan.subjects).selectinload(StudyPlanSubject.subject))
        .where(StudyPlan.career_id == career.id, StudyPlan.is_active.is_(True))
    )
    if study_plan is None:
        raise AcademicAssignmentError([f"No existe un Plan de Estudios activo para {career.acronym}."])
    plan_subjects = [
        item for item in study_plan.subjects if item.level_number == period_group.group.level_number
    ]
    if not plan_subjects:
        raise AcademicAssignmentError(
            [
                f"El Plan de Estudios activo de {career.acronym} no tiene materias para el nivel "
                f"{period_group.group.level_number}."
            ]
        )
    return sorted(plan_subjects, key=lambda item: item.display_order)


def prepare_academic_assignments(db: Session, period_group: PeriodGroup) -> int:
    academic_gate(db)
    db.refresh(period_group)
    db.expire(period_group, ["period", "group", "academic_assignments"])
    if not period_group.period.is_active:
        raise AcademicAssignmentError(
            ["No puedes preparar carga académica para un periodo que no está activo."]
        )
    if not period_group.group.is_active:
        raise AcademicAssignmentError(["El grupo estructural de esta operación está inactivo."])
    plan_subjects = get_active_plan_level_subjects(db, period_group)
    existing_subject_ids = set(
        db.scalars(
            select(AcademicAssignment.subject_id).where(
                AcademicAssignment.period_group_id == period_group.id
            )
        ).all()
    )
    created = 0
    for plan_subject in plan_subjects:
        if plan_subject.subject_id not in existing_subject_ids:
            db.add(
                AcademicAssignment(
                    period_group_id=period_group.id,
                    subject_id=plan_subject.subject_id,
                    teacher_id=None,
                    weekly_hours=None,
                    is_active=True,
                )
            )
            created += 1
    return created


def validate_assignment_change(db, assignment, *, teacher_id, weekly_hours, is_active,
                               subject_id=None, period_group_id=None, permissions=None):
    """Validate a complete command without mutating; caller holds the academic gate."""
    teacher, hours = validate_assignment_update(db, assignment, str(teacher_id or ""), str(weekly_hours) if weekly_hours is not None else "")
    subject = assignment.subject_id if subject_id is None else subject_id
    group = assignment.period_group_id if period_group_id is None else period_group_id
    identity_changed = (teacher.id if teacher else None, subject, group) != (assignment.teacher_id, assignment.subject_id, assignment.period_group_id)
    required = []
    if identity_changed:
        required.append("academico.asignaciones.cambiar_identidad")
    if hours != assignment.weekly_hours:
        required.append("academico.asignaciones.ajustar_horas")
    if is_active != assignment.is_active:
        required.append("academico.asignaciones.activar" if is_active else "academico.asignaciones.desactivar")
    if permissions is not None:
        require_grants(permissions, *required)
    if identity_changed and assignment_referenced(db, assignment.id):
        raise AcademicAssignmentError(["Esta asignación ya forma parte de una evaluación iniciada y no puede cambiar de docente, materia o grupo por periodo."])
    if db.get(Subject, subject) is None or db.get(PeriodGroup, group) is None:
        raise AcademicAssignmentError(["Selecciona una materia y grupo por periodo válidos."])
    duplicate = db.scalar(select(AcademicAssignment.id).where(
        AcademicAssignment.period_group_id == group, AcademicAssignment.subject_id == subject,
        AcademicAssignment.id != assignment.id).limit(1))
    if duplicate is not None:
        raise AcademicAssignmentError(["La materia ya está registrada en ese grupo por periodo."])
    return {"teacher_id": teacher.id if teacher else None, "weekly_hours": hours,
            "is_active": is_active, "subject_id": subject, "period_group_id": group}


def update_academic_assignment(db, assignment_id, *, teacher_id, weekly_hours, is_active,
                               subject_id=None, period_group_id=None, permissions=None, expected_group_id=None):
    academic_gate(db)
    assignment = db.scalar(select(AcademicAssignment).where(AcademicAssignment.id == assignment_id)
                           .with_for_update().execution_options(populate_existing=True))
    if assignment is None or (expected_group_id is not None and assignment.period_group_id != expected_group_id):
        raise AcademicAssignmentError(["La asignación no pertenece al grupo por periodo de esta operación."])
    values = validate_assignment_change(db, assignment, teacher_id=teacher_id, weekly_hours=weekly_hours,
        is_active=is_active, subject_id=subject_id, period_group_id=period_group_id, permissions=permissions)
    for field, value in values.items():
        if getattr(assignment, field) != value:
            setattr(assignment, field, value)
    return assignment


def delete_academic_assignment(db, assignment_id, *, permissions=None):
    academic_gate(db)
    assignment = db.scalar(select(AcademicAssignment).where(AcademicAssignment.id == assignment_id)
                           .with_for_update().execution_options(populate_existing=True))
    if permissions is not None:
        require_grants(permissions, "academico.asignaciones.eliminar")
    if assignment is None:
        raise AcademicAssignmentError(["Asignación no encontrada."])
    if assignment_referenced(db, assignment.id):
        raise AcademicAssignmentError(["No puedes eliminar una asignación referenciada por Evaluación."])
    db.delete(assignment)


def validate_assignment_update(
    db: Session,
    assignment: AcademicAssignment,
    teacher_id: str,
    weekly_hours: str,
) -> tuple[Teacher | None, int | None]:
    errors: list[str] = []
    teacher_id = teacher_id.strip()
    weekly_hours = weekly_hours.strip()

    try:
        parsed_teacher_id = int(teacher_id) if teacher_id else None
    except ValueError:
        parsed_teacher_id = -1
    teacher = db.scalar(select(Teacher).where(Teacher.id == parsed_teacher_id)
                        .execution_options(populate_existing=True)) if parsed_teacher_id else None
    if parsed_teacher_id == -1 or (parsed_teacher_id is not None and teacher is None):
        errors.append("Selecciona un docente válido.")
    elif teacher is not None and not teacher.is_active and teacher.id != assignment.teacher_id:
        errors.append("Selecciona un docente activo para esta asignación.")

    try:
        parsed_weekly_hours = int(weekly_hours) if weekly_hours else None
    except ValueError:
        parsed_weekly_hours = 0
    if parsed_weekly_hours is not None and parsed_weekly_hours <= 0:
        errors.append("Las horas semanales deben ser un número mayor a cero.")

    if teacher is None and parsed_weekly_hours is not None:
        errors.append("Selecciona un docente o deja las horas sin capturar.")
    if teacher is not None and parsed_weekly_hours is None:
        errors.append("Indica las horas semanales para asignar un docente.")

    if errors:
        raise AcademicAssignmentError(errors)
    return teacher, parsed_weekly_hours


def get_assignment_or_404(db: Session, assignment_id: int, period_group_id: int) -> AcademicAssignment | None:
    assignment = db.get(AcademicAssignment, assignment_id)
    if assignment is None or assignment.period_group_id != period_group_id:
        return None
    return assignment


def summarize_period_group(db: Session, period_group: PeriodGroup) -> LoadSummary:
    assignments = db.scalars(
        select(AcademicAssignment).where(AcademicAssignment.period_group_id == period_group.id)
    ).all()
    prepared_subjects = len(assignments)
    active_assignments = [assignment for assignment in assignments if assignment.is_active]
    assigned_subjects = sum(assignment_status(assignment) == "Asignada" for assignment in assignments)
    inactive_subjects = prepared_subjects - len(active_assignments)
    expected_subjects = prepared_subjects
    if expected_subjects == 0:
        expected_subjects = db.scalar(
            select(func.count())
            .select_from(StudyPlanSubject)
            .join(StudyPlan)
            .where(
                StudyPlan.career_id == period_group.group.career_id,
                StudyPlan.is_active.is_(True),
                StudyPlanSubject.level_number == period_group.group.level_number,
            )
        ) or 0
    pending_subjects = expected_subjects - assigned_subjects - inactive_subjects
    return LoadSummary(
        expected_subjects=expected_subjects,
        prepared_subjects=prepared_subjects,
        active_subjects=len(active_assignments),
        assigned_subjects=assigned_subjects,
        pending_subjects=max(pending_subjects, 0),
        inactive_subjects=inactive_subjects,
        weekly_hours=sum(
            assignment.weekly_hours or 0 for assignment in active_assignments
        ),
    )
