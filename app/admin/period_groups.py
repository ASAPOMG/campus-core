from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin.careers import normalize_spaces
from app.admin.models import AcademicPeriod, Group, PeriodGroup


@dataclass
class PeriodGroupFormData:
    period_id: str
    group_id: str
    student_count: str
    is_active: bool


class PeriodGroupValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def form_data_from_period_group(period_group: PeriodGroup) -> PeriodGroupFormData:
    return PeriodGroupFormData(
        str(period_group.period_id),
        str(period_group.group_id),
        str(period_group.student_count) if period_group.student_count is not None else "",
        period_group.is_active,
    )


def validate_period_group_form(
    db: Session,
    form_data: PeriodGroupFormData,
) -> tuple[AcademicPeriod, Group, int | None]:
    errors: list[str] = []
    period_id = normalize_spaces(form_data.period_id)
    group_id = normalize_spaces(form_data.group_id)

    try:
        parsed_period_id = int(period_id)
    except ValueError:
        parsed_period_id = 0
    period = db.get(AcademicPeriod, parsed_period_id) if parsed_period_id else None
    if period is None:
        errors.append("Selecciona un periodo válido.")
    elif not period.is_active:
        errors.append("Sólo puedes registrar grupos en el periodo activo.")

    try:
        parsed_group_id = int(group_id)
    except ValueError:
        parsed_group_id = 0
    group = db.get(Group, parsed_group_id) if parsed_group_id else None
    if group is None:
        errors.append("Selecciona un grupo válido.")
    elif not group.is_active:
        errors.append("Sólo puedes registrar grupos estructurales activos.")

    raw_student_count = normalize_spaces(form_data.student_count)
    try:
        student_count = int(raw_student_count) if raw_student_count else None
    except ValueError:
        student_count = -1
    if student_count is not None and student_count < 0:
        errors.append("La cantidad de alumnos debe ser un número igual o mayor a cero.")

    if period is not None and group is not None:
        duplicate = db.scalar(
            select(PeriodGroup.id).where(
                PeriodGroup.period_id == period.id,
                PeriodGroup.group_id == group.id,
            )
        )
        if duplicate is not None:
            errors.append("Ese grupo ya está registrado en el periodo seleccionado.")

    if errors:
        raise PeriodGroupValidationError(errors)

    return period, group, student_count


def validate_student_count(value: str) -> int | None:
    if not normalize_spaces(value):
        return None
    try:
        student_count = int(normalize_spaces(value))
    except ValueError:
        student_count = -1
    if student_count < 0:
        raise PeriodGroupValidationError(["La cantidad de alumnos debe ser un número igual o mayor a cero."])
    return student_count
