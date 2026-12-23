from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.admin.models import AcademicPeriod


@dataclass
class PeriodFormData:
    name: str
    start_date: str
    end_date: str
    is_active: bool


class PeriodValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


def form_data_from_period(period: AcademicPeriod) -> PeriodFormData:
    return PeriodFormData(
        name=period.name,
        start_date=period.start_date.isoformat() if period.start_date else "",
        end_date=period.end_date.isoformat() if period.end_date else "",
        is_active=period.is_active,
    )


def validate_period_form(
    db: Session,
    form_data: PeriodFormData,
    period_id: int | None = None,
) -> tuple[str, date, date]:
    name = form_data.name.strip()
    errors: list[str] = []

    if not name:
        errors.append("La clave del periodo es obligatoria.")

    try:
        start_date = date.fromisoformat(form_data.start_date)
    except ValueError:
        start_date = None
        errors.append("Indica una fecha de inicio válida.")

    try:
        end_date = date.fromisoformat(form_data.end_date)
    except ValueError:
        end_date = None
        errors.append("Indica una fecha de término válida.")

    if start_date and end_date and end_date <= start_date:
        errors.append("La fecha de término debe ser posterior a la fecha de inicio.")

    if name:
        duplicate_query = select(AcademicPeriod.id).where(func.lower(AcademicPeriod.name) == name.casefold())
        if period_id is not None:
            duplicate_query = duplicate_query.where(AcademicPeriod.id != period_id)
        if db.scalar(duplicate_query) is not None:
            errors.append("Ya existe un periodo con esa clave.")

    if errors:
        raise PeriodValidationError(errors)

    return name, start_date, end_date


def activate_period(db: Session, period: AcademicPeriod) -> None:
    """Keeps the single-active-period invariant within the current transaction."""
    db.execute(text("LOCK TABLE academic_periods IN SHARE ROW EXCLUSIVE MODE"))
    db.execute(
        update(AcademicPeriod)
        .where(AcademicPeriod.is_active.is_(True), AcademicPeriod.id != period.id)
        .values(is_active=False)
    )
    period.is_active = True


def deactivate_period(period: AcademicPeriod) -> None:
    period.is_active = False
