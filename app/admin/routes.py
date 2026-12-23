from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.models import AcademicPeriod
from app.admin.periods import (
    PeriodFormData,
    PeriodValidationError,
    activate_period,
    deactivate_period,
    form_data_from_period,
    validate_period_form,
)
from app.admin.context import admin_context
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates

router = APIRouter(prefix="/admin", tags=["admin"])

PeriodSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Periodo creado correctamente.",
    "updated": "Periodo actualizado correctamente.",
    "activated": "Periodo activado correctamente.",
    "deactivated": "Periodo desactivado correctamente.",
}


def get_period_or_404(db: Session, period_id: int) -> AcademicPeriod:
    period = db.get(AcademicPeriod, period_id)
    if period is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Periodo no encontrado.")
    return period


@router.get("", response_class=HTMLResponse)
def admin_home(request: Request, current_user: User = Depends(get_current_user)):
    return templates.TemplateResponse(
        "admin.html",
        admin_context(request, current_user),
    )


@router.get("/periodos", response_class=HTMLResponse)
def period_list(
    request: Request,
    success: PeriodSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    periods = db.scalars(
        select(AcademicPeriod).order_by(
            AcademicPeriod.is_active.desc(), AcademicPeriod.start_date.desc(), AcademicPeriod.name.desc()
        )
    ).all()
    return templates.TemplateResponse(
        "period_list.html",
        admin_context(
            request,
            current_user,
            periods=periods,
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/periodos/nuevo", response_class=HTMLResponse)
def period_create_form(request: Request, current_user: User = Depends(get_current_user)):
    return templates.TemplateResponse(
        "period_form.html",
        admin_context(
            request,
            current_user,
            form_title="Nuevo periodo",
            form_description="Registra un ciclo académico para conservar el historial institucional.",
            form_action="/admin/periodos",
            form_data=PeriodFormData("", "", "", False),
            errors=[],
            submit_label="Crear periodo",
            period=None,
        ),
    )


@router.post("/periodos")
@academic_write
def period_create(
    request: Request,
    name: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = PeriodFormData(name, start_date, end_date, is_active)
    try:
        clean_name, clean_start_date, clean_end_date = validate_period_form(db, form_data)
    except PeriodValidationError as error:
        return templates.TemplateResponse(
            "period_form.html",
            admin_context(
                request,
                current_user,
                form_title="Nuevo periodo",
                form_description="Registra un ciclo académico para conservar el historial institucional.",
                form_action="/admin/periodos",
                form_data=form_data,
                errors=error.errors,
                submit_label="Crear periodo",
                period=None,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    period = AcademicPeriod(name=clean_name, start_date=clean_start_date, end_date=clean_end_date)
    db.add(period)
    db.flush()
    if form_data.is_active:
        activate_period(db, period)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return templates.TemplateResponse(
            "period_form.html",
            admin_context(
                request,
                current_user,
                form_title="Nuevo periodo",
                form_description="Registra un ciclo académico para conservar el historial institucional.",
                form_action="/admin/periodos",
                form_data=form_data,
                errors=["Ya existe un periodo con esa clave."],
                submit_label="Crear periodo",
                period=None,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/periodos?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/periodos/{period_id}/editar", response_class=HTMLResponse)
def period_edit_form(
    period_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period = get_period_or_404(db, period_id)
    return templates.TemplateResponse(
        "period_form.html",
        admin_context(
            request,
            current_user,
            form_title=f"Editar {period.name}",
            form_description="Actualiza los datos sin perder el historial del periodo.",
            form_action=f"/admin/periodos/{period.id}",
            form_data=form_data_from_period(period),
            errors=[],
            submit_label="Guardar cambios",
            period=period,
        ),
    )


@router.post("/periodos/{period_id}")
@academic_write
def period_update(
    period_id: int,
    request: Request,
    name: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period = get_period_or_404(db, period_id)
    form_data = PeriodFormData(name, start_date, end_date, is_active)
    try:
        clean_name, clean_start_date, clean_end_date = validate_period_form(db, form_data, period.id)
    except PeriodValidationError as error:
        return templates.TemplateResponse(
            "period_form.html",
            admin_context(
                request,
                current_user,
                form_title=f"Editar {period.name}",
                form_description="Corrige los campos indicados para actualizar el periodo.",
                form_action=f"/admin/periodos/{period.id}",
                form_data=form_data,
                errors=error.errors,
                submit_label="Guardar cambios",
                period=period,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    period.name = clean_name
    period.start_date = clean_start_date
    period.end_date = clean_end_date
    if form_data.is_active:
        activate_period(db, period)
    else:
        deactivate_period(period)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return templates.TemplateResponse(
            "period_form.html",
            admin_context(
                request,
                current_user,
                form_title=f"Editar {period.name}",
                form_description="Corrige los campos indicados para actualizar el periodo.",
                form_action=f"/admin/periodos/{period.id}",
                form_data=form_data,
                errors=["Ya existe un periodo con esa clave."],
                submit_label="Guardar cambios",
                period=period,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/periodos?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/periodos/{period_id}/activar")
@academic_write
def period_activate(
    period_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    period = get_period_or_404(db, period_id)
    activate_period(db, period)
    db.commit()
    return RedirectResponse(url="/admin/periodos?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/periodos/{period_id}/desactivar")
@academic_write
def period_deactivate(
    period_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    period = get_period_or_404(db, period_id)
    deactivate_period(period)
    db.commit()
    return RedirectResponse(url="/admin/periodos?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
