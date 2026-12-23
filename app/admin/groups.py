from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin.careers import normalize_spaces
from app.admin.models import Career, Group


SHIFT_LABELS = {
    "TM": "Turno Matutino",
    "TV": "Turno Vespertino",
    "TS": "Turno Sabatino",
}
SECTION_LABELS = {"": "Sin sección", "UNO": "UNO", "DOS": "DOS", "TRES": "TRES"}


@dataclass
class GroupFormData:
    career_id: str
    level_number: str
    shift: str
    is_active: bool
    section_code: str = ""


class GroupValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def normalize_section(value: str) -> str:
    return normalize_spaces(value).upper()


def group_code(career: Career, level_number: int, shift: str, section_code: str = "") -> str:
    section = normalize_section(section_code)
    base = f"{career.acronym}{level_number}{shift}".upper()
    return f"{base}-{section}" if section else base


def ensure_section_context(db: Session, *, career_id: int, level_number: int,
                           shift: str, section_code: str, group_id: int | None = None) -> None:
    """Participating writers hold the exclusive academic gate before this read.

    A legacy group is not an implicit UNO. Only a new structural context is
    checked: an explicit no-op may still update activity on existing data.
    """
    current = db.get(Group, group_id) if group_id is not None else None
    identity = (career_id, level_number, shift, section_code)
    if current is not None and identity == (
        current.career_id, current.level_number, current.shift, current.section_code
    ):
        return
    query = select(Group.id).where(
        Group.career_id == career_id, Group.level_number == level_number, Group.shift == shift,
        Group.section_code == "" if section_code else Group.section_code != "",
    )
    if group_id is not None:
        query = query.where(Group.id != group_id)
    if db.scalar(query.limit(1)) is not None:
        raise GroupValidationError([
            "La coexistencia de un grupo sin sección y secciones nuevas requiere una correspondencia institucional expresa."
        ])


def academic_level_label(career: Career, level_number: int) -> str:
    term = "Cuatrimestre" if career.academic_period_type == "CUATRIMESTRAL" else "Semestre"
    return f"{level_number}.º {term}"


def form_data_from_group(group: Group) -> GroupFormData:
    return GroupFormData(str(group.career_id), str(group.level_number), group.shift, group.is_active, group.section_code)


def validate_group_form(
    db: Session,
    form_data: GroupFormData,
    group_id: int | None = None,
) -> tuple[Career, int, str, str]:
    errors: list[str] = []
    career_id = normalize_spaces(form_data.career_id)
    shift = form_data.shift.strip().upper()
    section = normalize_section(form_data.section_code)

    try:
        parsed_career_id = int(career_id)
    except ValueError:
        parsed_career_id = 0
    career = db.get(Career, parsed_career_id) if parsed_career_id else None
    if career is None or not career.is_active:
        errors.append("Selecciona una carrera activa válida.")

    try:
        level_number = int(form_data.level_number)
    except ValueError:
        level_number = 0
    if level_number < 1:
        errors.append("Selecciona un nivel académico válido.")
    elif career is not None and level_number > career.total_levels:
        term = "cuatrimestre" if career.academic_period_type == "CUATRIMESTRAL" else "semestre"
        errors.append(f"El nivel debe estar entre 1 y {career.total_levels} para esta carrera ({term}s).")

    if shift not in SHIFT_LABELS:
        errors.append("Selecciona un turno válido.")
    if section not in SECTION_LABELS:
        errors.append("Selecciona una sección válida: sin sección, UNO, DOS o TRES.")

    code = group_code(career, level_number, shift, section) if career is not None and level_number >= 1 and shift else ""
    current = db.get(Group, group_id) if group_id is not None else None
    if current is not None and (parsed_career_id, level_number, shift, section) == (
        current.career_id, current.level_number, current.shift, current.section_code
    ):
        # Preserve legacy/custom codes even after descriptive acronym updates.
        code = current.code
    if career is not None and level_number >= 1 and shift in SHIFT_LABELS and section in SECTION_LABELS:
        combination_query = select(Group.id).where(
            Group.career_id == career.id,
            Group.level_number == level_number,
            Group.shift == shift,
            Group.section_code == section,
        )
        code_query = select(Group.id).where(Group.code == code)
        if group_id is not None:
            combination_query = combination_query.where(Group.id != group_id)
            code_query = code_query.where(Group.id != group_id)
        if db.scalar(combination_query) is not None:
            errors.append("Ya existe un grupo para esa carrera, nivel y turno con la misma sección.")
        elif db.scalar(code_query) is not None:
            errors.append("El código generado ya pertenece a otro grupo.")
        try:
            ensure_section_context(db, career_id=career.id, level_number=level_number,
                                   shift=shift, section_code=section, group_id=group_id)
        except GroupValidationError as error:
            errors.extend(error.errors)

    if errors:
        raise GroupValidationError(errors)

    return career, level_number, shift, code
