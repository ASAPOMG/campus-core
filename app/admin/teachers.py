from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.models import Teacher


@dataclass
class TeacherFormData:
    full_name: str
    is_active: bool


class TeacherValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def normalize_spaces(value: str) -> str:
    return " ".join(value.split())


def form_data_from_teacher(teacher: Teacher) -> TeacherFormData:
    return TeacherFormData(teacher.full_name, teacher.is_active)


def validate_teacher_form(
    db: Session,
    form_data: TeacherFormData,
    teacher_id: int | None = None,
) -> str:
    full_name = normalize_spaces(form_data.full_name)
    errors: list[str] = []

    if not full_name:
        errors.append("El nombre completo del docente es obligatorio.")

    if full_name:
        duplicate_query = select(Teacher.id).where(func.lower(Teacher.full_name) == full_name.casefold())
        if teacher_id is not None:
            duplicate_query = duplicate_query.where(Teacher.id != teacher_id)
        if db.scalar(duplicate_query) is not None:
            errors.append("Ya existe un docente con ese nombre.")

    if errors:
        raise TeacherValidationError(errors)

    return full_name
