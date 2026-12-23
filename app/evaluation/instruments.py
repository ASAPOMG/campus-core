from app.core.academic_locks import academic_service
"""Business rules for the versioned evaluation-instrument catalog."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.admin.models import (
    EvaluationDimension,
    EvaluationInstrument,
    EvaluationInstrumentVersion,
    EvaluationQuestion,
    EvaluationScale,
    EvaluationScaleOption,
)
from app.evaluation.service import EvaluationError
from app.evaluation.instrument_contracts import GENERIC, validate_contract_code, validate_instrument_contract


VERSION_DRAFT = "DRAFT"
VERSION_PUBLISHED = "PUBLISHED"
VERSION_ARCHIVED = "ARCHIVED"
QUESTION_SCALE = "SCALE"
QUESTION_OPEN_TEXT = "OPEN_TEXT"


def clean_text(value: str) -> str:
    return " ".join(value.split())


def optional_text(value: str) -> str | None:
    clean_value = clean_text(value)
    return clean_value or None


def positive_integer(value: str, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise EvaluationError([f"El orden de {label} debe ser un número entero positivo."]) from error
    if number < 1:
        raise EvaluationError([f"El orden de {label} debe ser mayor o igual a 1."])
    return number


def optional_integer(value: str, label: str) -> int | None:
    if not value.strip():
        return None
    try:
        return int(value)
    except ValueError as error:
        raise EvaluationError([f"{label} debe ser un número entero."]) from error


def require_draft(version: EvaluationInstrumentVersion) -> None:
    if version.status != VERSION_DRAFT:
        raise EvaluationError(["Las versiones publicadas o archivadas no pueden modificarse. Crea una nueva versión."])


def get_version(db: Session, version_id: int) -> EvaluationInstrumentVersion | None:
    return db.scalar(
        select(EvaluationInstrumentVersion)
        .options(
            joinedload(EvaluationInstrumentVersion.instrument),
            selectinload(EvaluationInstrumentVersion.dimensions),
            selectinload(EvaluationInstrumentVersion.scales).selectinload(EvaluationScale.options),
            selectinload(EvaluationInstrumentVersion.questions),
        )
        .where(EvaluationInstrumentVersion.id == version_id)
    )


def get_instrument(db: Session, instrument_id: int) -> EvaluationInstrument | None:
    return db.scalar(
        select(EvaluationInstrument)
        .options(selectinload(EvaluationInstrument.versions))
        .where(EvaluationInstrument.id == instrument_id)
    )


@academic_service
def create_instrument(
    db: Session, *, name: str, description: str, is_active: bool, contract_code: str = GENERIC
) -> EvaluationInstrument:
    validate_contract_code(contract_code)
    clean_name = clean_text(name)
    if not clean_name:
        raise EvaluationError(["El nombre del instrumento es obligatorio."])
    instrument = EvaluationInstrument(
        name=clean_name,
        description=optional_text(description),
        is_active=is_active,
        contract_code=contract_code,
    )
    db.add(instrument)
    db.flush()
    db.add(EvaluationInstrumentVersion(instrument_id=instrument.id, version_number=1, status=VERSION_DRAFT))
    db.flush()
    return instrument


@academic_service
def clone_version(db: Session, source: EvaluationInstrumentVersion) -> EvaluationInstrumentVersion:
    """Copy every mutable record into a fresh draft with new identifiers."""
    validate_contract_code(source.instrument.contract_code)
    db.refresh(source, attribute_names=["dimensions", "scales", "questions"])
    next_number = (db.scalar(
        select(func.coalesce(func.max(EvaluationInstrumentVersion.version_number), 0)).where(
            EvaluationInstrumentVersion.instrument_id == source.instrument_id
        )
    ) or 0) + 1
    clone = EvaluationInstrumentVersion(
        instrument_id=source.instrument_id,
        version_number=next_number,
        status=VERSION_DRAFT,
    )
    db.add(clone)
    db.flush()

    dimension_ids: dict[int, int] = {}
    for dimension in sorted(source.dimensions, key=lambda item: (item.display_order, item.id)):
        copied = EvaluationDimension(
            instrument_version_id=clone.id,
            name=dimension.name,
            description=dimension.description,
            display_order=dimension.display_order,
            is_active=dimension.is_active,
        )
        db.add(copied)
        db.flush()
        dimension_ids[dimension.id] = copied.id

    scale_ids: dict[int, int] = {}
    for scale in source.scales:
        db.refresh(scale, attribute_names=["options"])
        copied_scale = EvaluationScale(
            instrument_version_id=clone.id,
            name=scale.name,
            description=scale.description,
            is_active=scale.is_active,
        )
        db.add(copied_scale)
        db.flush()
        scale_ids[scale.id] = copied_scale.id
        for option in sorted(scale.options, key=lambda item: (item.display_order, item.id)):
            db.add(EvaluationScaleOption(
                scale_id=copied_scale.id,
                label=option.label,
                numeric_value=option.numeric_value,
                display_order=option.display_order,
                is_active=option.is_active,
            ))

    for question in sorted(source.questions, key=lambda item: (item.display_order, item.id)):
        db.add(EvaluationQuestion(
            instrument_version_id=clone.id,
            dimension_id=dimension_ids.get(question.dimension_id),
            text=question.text,
            question_type=question.question_type,
            scale_id=scale_ids.get(question.scale_id),
            display_order=question.display_order,
            is_required=question.is_required,
            is_active=question.is_active,
        ))
    db.flush()
    return clone


@academic_service
def add_or_update_dimension(
    db: Session, version: EvaluationInstrumentVersion, *, dimension: EvaluationDimension | None,
    name: str, description: str, display_order: str, is_active: bool,
) -> EvaluationDimension:
    require_draft(version)
    clean_name = clean_text(name)
    if not clean_name:
        raise EvaluationError(["El nombre de la dimensión es obligatorio."])
    order = positive_integer(display_order, "la dimensión")
    item = dimension or EvaluationDimension(instrument_version_id=version.id)
    if dimension and dimension.instrument_version_id != version.id:
        raise EvaluationError(["La dimensión no pertenece a esta versión."])
    item.name, item.description, item.display_order, item.is_active = clean_name, optional_text(description), order, is_active
    db.add(item)
    db.flush()
    return item


@academic_service
def add_or_update_scale(
    db: Session, version: EvaluationInstrumentVersion, *, scale: EvaluationScale | None,
    name: str, description: str, is_active: bool,
) -> EvaluationScale:
    require_draft(version)
    clean_name = clean_text(name)
    if not clean_name:
        raise EvaluationError(["El nombre de la escala es obligatorio."])
    item = scale or EvaluationScale(instrument_version_id=version.id)
    if scale and scale.instrument_version_id != version.id:
        raise EvaluationError(["La escala no pertenece a esta versión."])
    item.name, item.description, item.is_active = clean_name, optional_text(description), is_active
    db.add(item)
    db.flush()
    return item


@academic_service
def add_or_update_option(
    db: Session, version: EvaluationInstrumentVersion, *, option: EvaluationScaleOption | None,
    scale_id: str, label: str, numeric_value: str, display_order: str, is_active: bool,
) -> EvaluationScaleOption:
    require_draft(version)
    scale = db.get(EvaluationScale, int(scale_id)) if scale_id.isdigit() else None
    if scale is None or scale.instrument_version_id != version.id:
        raise EvaluationError(["Selecciona una escala de esta versión."])
    clean_label = clean_text(label)
    if not clean_label:
        raise EvaluationError(["La etiqueta de la opción es obligatoria."])
    item = option or EvaluationScaleOption(scale_id=scale.id)
    if option and option.scale_id != scale.id:
        raise EvaluationError(["La opción no pertenece a la escala seleccionada."])
    item.label = clean_label
    item.numeric_value = optional_integer(numeric_value, "El valor numérico")
    item.display_order = positive_integer(display_order, "la opción")
    item.is_active = is_active
    db.add(item)
    db.flush()
    return item


@academic_service
def add_or_update_question(
    db: Session, version: EvaluationInstrumentVersion, *, question: EvaluationQuestion | None,
    text: str, question_type: str, dimension_id: str, scale_id: str, display_order: str,
    is_required: bool, is_active: bool,
) -> EvaluationQuestion:
    require_draft(version)
    clean_question = clean_text(text)
    if not clean_question:
        raise EvaluationError(["El texto de la pregunta es obligatorio."])
    normalized_type = question_type.strip().upper()
    if normalized_type not in {QUESTION_SCALE, QUESTION_OPEN_TEXT}:
        raise EvaluationError(["Selecciona un tipo de pregunta válido."])
    dimension = db.get(EvaluationDimension, int(dimension_id)) if dimension_id.isdigit() else None
    if dimension is not None and dimension.instrument_version_id != version.id:
        raise EvaluationError(["La dimensión seleccionada no pertenece a esta versión."])
    scale = db.get(EvaluationScale, int(scale_id)) if scale_id.isdigit() else None
    if normalized_type == QUESTION_SCALE:
        if scale is None or scale.instrument_version_id != version.id:
            raise EvaluationError(["Las preguntas de escala requieren una escala de esta versión."])
    elif scale_id.strip():
        raise EvaluationError(["Las preguntas abiertas no pueden tener una escala asociada."])
    item = question or EvaluationQuestion(instrument_version_id=version.id)
    if question and question.instrument_version_id != version.id:
        raise EvaluationError(["La pregunta no pertenece a esta versión."])
    item.text = clean_question
    item.question_type = normalized_type
    item.dimension_id = dimension.id if dimension else None
    item.scale_id = scale.id if normalized_type == QUESTION_SCALE else None
    item.display_order = positive_integer(display_order, "la pregunta")
    item.is_required = is_required
    item.is_active = is_active
    db.add(item)
    db.flush()
    return item


def validate_version_for_publication(db: Session, version: EvaluationInstrumentVersion) -> None:
    require_draft(version)
    validate_instrument_contract(db, version)
    questions = db.scalars(
        select(EvaluationQuestion).where(
            EvaluationQuestion.instrument_version_id == version.id,
            EvaluationQuestion.is_active.is_(True),
        )
    ).all()
    errors: list[str] = []
    if not questions:
        errors.append("Agrega al menos una pregunta activa antes de publicar.")
    scales = {
        scale.id: scale for scale in db.scalars(
            select(EvaluationScale).where(EvaluationScale.instrument_version_id == version.id)
        ).all()
    }
    dimensions = {
        dimension.id: dimension for dimension in db.scalars(
            select(EvaluationDimension).where(EvaluationDimension.instrument_version_id == version.id)
        ).all()
    }
    for question in questions:
        if question.question_type == QUESTION_SCALE:
            scale = scales.get(question.scale_id)
            if scale is None or not scale.is_active:
                errors.append(f"La pregunta {question.display_order} necesita una escala activa de esta versión.")
            else:
                active_options = db.scalar(
                    select(func.count()).select_from(EvaluationScaleOption).where(
                        EvaluationScaleOption.scale_id == scale.id,
                        EvaluationScaleOption.is_active.is_(True),
                    )
                ) or 0
                if active_options == 0:
                    errors.append(f"La escala '{scale.name}' necesita al menos una opción activa.")
        elif question.question_type == QUESTION_OPEN_TEXT:
            if question.scale_id is not None:
                errors.append(f"La pregunta abierta {question.display_order} no puede tener escala.")
        else:
            errors.append(f"La pregunta {question.display_order} tiene un tipo no válido.")
        if question.dimension_id is not None and question.dimension_id not in dimensions:
            errors.append(f"La dimensión de la pregunta {question.display_order} no pertenece a esta versión.")
    if errors:
        raise EvaluationError(errors)


@academic_service
def publish_version(db: Session, version: EvaluationInstrumentVersion) -> None:
    from app.evaluation.institutional import proposal_publication_gate
    proposal_publication_gate(db, version)
    validate_version_for_publication(db, version)
    version.status = VERSION_PUBLISHED
    version.published_at = datetime.now(timezone.utc)
    db.flush()


def published_versions(db: Session) -> list[EvaluationInstrumentVersion]:
    return db.scalars(
        select(EvaluationInstrumentVersion)
        .options(joinedload(EvaluationInstrumentVersion.instrument))
        .where(EvaluationInstrumentVersion.status == VERSION_PUBLISHED)
        .order_by(EvaluationInstrument.name, EvaluationInstrumentVersion.version_number.desc())
        .join(EvaluationInstrumentVersion.instrument)
    ).all()
