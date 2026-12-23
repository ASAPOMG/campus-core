from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.models import Career


@dataclass
class CareerFormData:
    name: str
    acronym: str
    academic_period_type: str
    total_levels: str
    is_active: bool


class CareerValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def normalize_spaces(value: str) -> str:
    return " ".join(value.split())


def form_data_from_career(career: Career) -> CareerFormData:
    return CareerFormData(
        career.name,
        career.acronym,
        career.academic_period_type,
        str(career.total_levels),
        career.is_active,
    )


def validate_career_form(
    db: Session,
    form_data: CareerFormData,
    career_id: int | None = None,
) -> tuple[str, str, str, int]:
    name = normalize_spaces(form_data.name)
    acronym = normalize_spaces(form_data.acronym).upper()
    academic_period_type = form_data.academic_period_type.strip().upper()
    errors: list[str] = []

    if not name:
        errors.append("El nombre de la carrera es obligatorio.")
    if not acronym:
        errors.append("La sigla de la carrera es obligatoria.")
    if academic_period_type not in {"CUATRIMESTRAL", "SEMESTRAL"}:
        errors.append("Selecciona un tipo de periodo académico válido.")
    try:
        total_levels = int(form_data.total_levels)
    except ValueError:
        total_levels = 0
    if total_levels < 1:
        errors.append("La duración debe indicar al menos un nivel académico.")

    if name:
        name_query = select(Career.id).where(func.lower(Career.name) == name.casefold())
        if career_id is not None:
            name_query = name_query.where(Career.id != career_id)
        if db.scalar(name_query) is not None:
            errors.append("Ya existe una carrera con ese nombre.")

    if acronym:
        acronym_query = select(Career.id).where(func.lower(Career.acronym) == acronym.casefold())
        if career_id is not None:
            acronym_query = acronym_query.where(Career.id != career_id)
        if db.scalar(acronym_query) is not None:
            errors.append("Ya existe una carrera con esa sigla.")

    if errors:
        raise CareerValidationError(errors)

    return name, acronym, academic_period_type, total_levels
