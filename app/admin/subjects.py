from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.models import Subject


@dataclass
class SubjectFormData:
    name: str
    code: str
    is_active: bool


class SubjectValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def normalize_spaces(value: str) -> str:
    return " ".join(value.split())


def form_data_from_subject(subject: Subject) -> SubjectFormData:
    return SubjectFormData(subject.name, subject.code or "", subject.is_active)


def validate_subject_form(
    db: Session,
    form_data: SubjectFormData,
    subject_id: int | None = None,
) -> tuple[str, str | None]:
    name = normalize_spaces(form_data.name)
    code = normalize_spaces(form_data.code) or None
    errors: list[str] = []

    if not name:
        errors.append("El nombre de la materia es obligatorio.")

    if name:
        duplicate_query = select(Subject.id).where(func.lower(Subject.name) == name.casefold())
        if subject_id is not None:
            duplicate_query = duplicate_query.where(Subject.id != subject_id)
        if db.scalar(duplicate_query) is not None:
            errors.append("Ya existe una materia con ese nombre.")

    if errors:
        raise SubjectValidationError(errors)

    return name, code
