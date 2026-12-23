from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.admin.context import admin_context
from app.admin.models import (
    EvaluationDimension,
    EvaluationInstrument,
    EvaluationQuestion,
    EvaluationScale,
    EvaluationScaleOption,
)
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates
from app.evaluation.instruments import (
    QUESTION_OPEN_TEXT,
    VERSION_DRAFT,
    VERSION_PUBLISHED,
    add_or_update_dimension,
    add_or_update_option,
    add_or_update_question,
    add_or_update_scale,
    clone_version,
    create_instrument,
    get_instrument,
    get_version,
    publish_version,
)
from app.evaluation.service import EvaluationError


router = APIRouter(prefix="/admin/evaluaciones", tags=["evaluation-instruments"])
InstrumentSuccess = Literal["created", "cloned", "saved", "published"]
SUCCESS_MESSAGES = {
    "created": "Instrumento creado con su versión 1 en borrador.",
    "cloned": "Nueva versión creada como borrador.",
    "saved": "Configuración guardada correctamente.",
    "published": "Versión publicada. Su estructura quedó congelada.",
}


def redirect_version(version_id: int, *, success: InstrumentSuccess | None = None, error: str | None = None):
    query = f"?success={success}" if success else ""
    if error:
        from urllib.parse import urlencode
        query = "?" + urlencode({"error": error})
    return RedirectResponse(f"/admin/evaluaciones/versiones/{version_id}{query}", status_code=status.HTTP_303_SEE_OTHER)


def version_context(request: Request, current_user: User, version_id: int, db: Session, **context):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión de instrumento no encontrada.")
    dimensions = sorted(version.dimensions, key=lambda item: (item.display_order, item.id))
    scales = sorted(version.scales, key=lambda item: (item.name.casefold(), item.id))
    for scale in scales:
        scale.options.sort(key=lambda item: (item.display_order, item.id))
    questions = sorted(version.questions, key=lambda item: (item.display_order, item.id))
    return admin_context(
        request,
        current_user,
        version=version,
        dimensions=dimensions,
        scales=scales,
        questions=questions,
        dimensions_by_id={item.id: item for item in dimensions},
        scales_by_id={item.id: item for item in scales},
        is_draft=version.status == VERSION_DRAFT,
        **context,
    )


def write_error(db: Session, version_id: int, error: Exception):
    db.rollback()
    if isinstance(error, EvaluationError):
        return redirect_version(version_id, error=" ".join(error.errors))
    return redirect_version(version_id, error="No fue posible guardar. Revisa que los órdenes y nombres no estén duplicados.")


@router.get("/instrumentos", response_class=HTMLResponse)
def instrument_list(
    request: Request, success: InstrumentSuccess | None = None, db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    instruments = db.scalars(
        select(EvaluationInstrument)
        .options(selectinload(EvaluationInstrument.versions))
        .order_by(EvaluationInstrument.name)
    ).all()
    return templates.TemplateResponse(
        "evaluation_instrument_list.html",
        admin_context(request, current_user, instruments=instruments, success_message=SUCCESS_MESSAGES.get(success)),
    )


@router.get("/instrumentos/nuevo", response_class=HTMLResponse)
def instrument_create_form(request: Request, current_user: User = Depends(get_current_user)):
    return templates.TemplateResponse(
        "evaluation_instrument_form.html",
        admin_context(request, current_user, form_data={"name": "", "description": "", "is_active": True}, errors=[]),
    )


@router.post("/instrumentos")
def instrument_create(
    request: Request, name: str = Form(""), description: str = Form(""), is_active: bool = Form(False),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    form_data = {"name": name, "description": description, "is_active": is_active}
    try:
        instrument = create_instrument(db, name=name, description=description, is_active=is_active)
        db.commit()
        version = instrument.versions[0]
    except (EvaluationError, IntegrityError) as error:
        db.rollback()
        errors = error.errors if isinstance(error, EvaluationError) else ["Ya existe un instrumento con ese nombre."]
        return templates.TemplateResponse(
            "evaluation_instrument_form.html", admin_context(request, current_user, form_data=form_data, errors=errors),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(f"/admin/evaluaciones/versiones/{version.id}?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/instrumentos/{instrument_id}", response_class=HTMLResponse)
def instrument_detail(
    instrument_id: int, request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    instrument = get_instrument(db, instrument_id)
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrumento no encontrado.")
    return templates.TemplateResponse(
        "evaluation_instrument_detail.html",
        admin_context(request, current_user, instrument=instrument, versions=sorted(instrument.versions, key=lambda item: item.version_number, reverse=True)),
    )


@router.post("/instrumentos/{instrument_id}/versiones")
def instrument_clone_version(
    instrument_id: int, source_version_id: int = Form(...), db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    source = get_version(db, source_version_id)
    if source is None or source.instrument_id != instrument_id:
        raise HTTPException(status_code=404, detail="Versión de origen no encontrada.")
    try:
        clone = clone_version(db, source)
        db.commit()
    except IntegrityError:
        db.rollback()
        return RedirectResponse(f"/admin/evaluaciones/instrumentos/{instrument_id}", status_code=status.HTTP_303_SEE_OTHER)
    return redirect_version(clone.id, success="cloned")


@router.get("/versiones/{version_id}", response_class=HTMLResponse)
@router.get("/versiones/{version_id}/editar", response_class=HTMLResponse)
def version_detail(
    version_id: int, request: Request, success: InstrumentSuccess | None = None, error: str | None = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    return templates.TemplateResponse(
        "evaluation_instrument_version.html",
        version_context(request, current_user, version_id, db, success_message=SUCCESS_MESSAGES.get(success), error_message=error),
    )


@router.post("/versiones/{version_id}/dimensiones")
def dimension_create(version_id: int, name: str = Form(""), description: str = Form(""), display_order: str = Form("1"), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión no encontrada.")
    try:
        add_or_update_dimension(db, version, dimension=None, name=name, description=description, display_order=display_order, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/dimensiones/{dimension_id}")
def dimension_update(version_id: int, dimension_id: int, name: str = Form(""), description: str = Form(""), display_order: str = Form("1"), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    dimension = db.get(EvaluationDimension, dimension_id)
    if version is None or dimension is None:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")
    try:
        add_or_update_dimension(db, version, dimension=dimension, name=name, description=description, display_order=display_order, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/escalas")
def scale_create(version_id: int, name: str = Form(""), description: str = Form(""), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión no encontrada.")
    try:
        add_or_update_scale(db, version, scale=None, name=name, description=description, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/escalas/{scale_id}")
def scale_update(version_id: int, scale_id: int, name: str = Form(""), description: str = Form(""), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version, scale = get_version(db, version_id), db.get(EvaluationScale, scale_id)
    if version is None or scale is None:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")
    try:
        add_or_update_scale(db, version, scale=scale, name=name, description=description, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/escalas/{scale_id}/opciones")
def option_create(version_id: int, scale_id: int, label: str = Form(""), numeric_value: str = Form(""), display_order: str = Form("1"), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión no encontrada.")
    try:
        add_or_update_option(db, version, option=None, scale_id=str(scale_id), label=label, numeric_value=numeric_value, display_order=display_order, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/opciones/{option_id}")
def option_update(version_id: int, option_id: int, scale_id: str = Form(""), label: str = Form(""), numeric_value: str = Form(""), display_order: str = Form("1"), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version, option = get_version(db, version_id), db.get(EvaluationScaleOption, option_id)
    if version is None or option is None:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")
    try:
        add_or_update_option(db, version, option=option, scale_id=scale_id, label=label, numeric_value=numeric_value, display_order=display_order, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/preguntas")
def question_create(version_id: int, text: str = Form(""), question_type: str = Form(QUESTION_OPEN_TEXT), dimension_id: str = Form(""), scale_id: str = Form(""), display_order: str = Form("1"), is_required: bool = Form(False), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión no encontrada.")
    try:
        add_or_update_question(db, version, question=None, text=text, question_type=question_type, dimension_id=dimension_id, scale_id=scale_id, display_order=display_order, is_required=is_required, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/preguntas/{question_id}")
def question_update(version_id: int, question_id: int, text: str = Form(""), question_type: str = Form(QUESTION_OPEN_TEXT), dimension_id: str = Form(""), scale_id: str = Form(""), display_order: str = Form("1"), is_required: bool = Form(False), is_active: bool = Form(False), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version, question = get_version(db, version_id), db.get(EvaluationQuestion, question_id)
    if version is None or question is None:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")
    try:
        add_or_update_question(db, version, question=question, text=text, question_type=question_type, dimension_id=dimension_id, scale_id=scale_id, display_order=display_order, is_required=is_required, is_active=is_active)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="saved")


@router.post("/versiones/{version_id}/publicar")
def version_publish(version_id: int, db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    version = get_version(db, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Versión no encontrada.")
    try:
        publish_version(db, version)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        return write_error(db, version_id, error)
    return redirect_version(version_id, success="published")


@router.get("/versiones/{version_id}/previsualizar", response_class=HTMLResponse)
def version_preview(version_id: int, request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    context = version_context(request, current_user, version_id, db)
    return templates.TemplateResponse("evaluation_instrument_preview.html", context)
