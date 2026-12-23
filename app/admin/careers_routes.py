from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.careers import (
    CareerFormData,
    CareerValidationError,
    form_data_from_career,
    validate_career_form,
)
from app.admin.context import admin_context
from app.admin.models import Career
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.admin.academic_protection import http_history_guard, protect_career
from app.core.templates import templates


router = APIRouter(prefix="/admin/carreras", tags=["careers"])

CareerSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Carrera creada correctamente.",
    "updated": "Carrera actualizada correctamente.",
    "activated": "Carrera activada correctamente.",
    "deactivated": "Carrera desactivada correctamente.",
}


def get_career_or_404(db: Session, career_id: int) -> Career:
    career = db.get(Career, career_id)
    if career is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Carrera no encontrada.")
    return career


def render_career_form(
    request: Request,
    current_user: User,
    form_title: str,
    form_description: str,
    form_action: str,
    form_data: CareerFormData,
    submit_label: str,
    career: Career | None,
    errors: list[str] | None = None,
    response_status: int = status.HTTP_200_OK,
):
    return templates.TemplateResponse(
        "career_form.html",
        admin_context(
            request,
            current_user,
            form_title=form_title,
            form_description=form_description,
            form_action=form_action,
            form_data=form_data,
            errors=errors or [],
            submit_label=submit_label,
            career=career,
        ),
        status_code=response_status,
    )


@router.get("", response_class=HTMLResponse)
def career_list(
    request: Request,
    success: CareerSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    careers = db.scalars(select(Career).order_by(Career.is_active.desc(), Career.name.asc())).all()
    return templates.TemplateResponse(
        "career_list.html",
        admin_context(
            request,
            current_user,
            careers=careers,
            active_careers=sum(career.is_active for career in careers),
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/nueva", response_class=HTMLResponse)
def career_create_form(request: Request, current_user: User = Depends(get_current_user)):
    return render_career_form(
        request,
        current_user,
        "Nueva carrera",
        "Registra un programa académico que podrá vincularse con grupos y cargas académicas.",
        "/admin/carreras",
        CareerFormData("", "", "CUATRIMESTRAL", "", True),
        "Crear carrera",
        None,
    )


@router.post("")
@academic_write
def career_create(
    request: Request,
    name: str = Form(""),
    acronym: str = Form(""),
    academic_period_type: str = Form("CUATRIMESTRAL"),
    total_levels: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = CareerFormData(name, acronym, academic_period_type, total_levels, is_active)
    try:
        clean_name, clean_acronym, clean_period_type, clean_total_levels = validate_career_form(db, form_data)
    except CareerValidationError as error:
        return render_career_form(
            request,
            current_user,
            "Nueva carrera",
            "Corrige los campos indicados para registrar la carrera.",
            "/admin/carreras",
            form_data,
            "Crear carrera",
            None,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    career = Career(
        name=clean_name,
        acronym=clean_acronym,
        academic_period_type=clean_period_type,
        total_levels=clean_total_levels,
        is_active=form_data.is_active,
    )
    db.add(career)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_career_form(
            request,
            current_user,
            "Nueva carrera",
            "Corrige los campos indicados para registrar la carrera.",
            "/admin/carreras",
            form_data,
            "Crear carrera",
            None,
            ["El nombre o la sigla ya pertenecen a otra carrera."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/carreras?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/{career_id}/editar", response_class=HTMLResponse)
def career_edit_form(
    career_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    return render_career_form(
        request,
        current_user,
        f"Editar {career.acronym}",
        "Actualiza la carrera sin eliminar su historial institucional.",
        f"/admin/carreras/{career.id}",
        form_data_from_career(career),
        "Guardar cambios",
        career,
    )


@router.post("/{career_id}")
@academic_write
def career_update(
    career_id: int,
    request: Request,
    name: str = Form(""),
    acronym: str = Form(""),
    academic_period_type: str = Form("CUATRIMESTRAL"),
    total_levels: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    form_data = CareerFormData(name, acronym, academic_period_type, total_levels, is_active)
    try:
        clean_name, clean_acronym, clean_period_type, clean_total_levels = validate_career_form(
            db, form_data, career.id
        )
    except CareerValidationError as error:
        return render_career_form(
            request,
            current_user,
            f"Editar {career.acronym}",
            "Corrige los campos indicados para actualizar la carrera.",
            f"/admin/carreras/{career.id}",
            form_data,
            "Guardar cambios",
            career,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    http_history_guard(protect_career, db, career, academic_period_type=clean_period_type, total_levels=clean_total_levels)
    career.name = clean_name
    career.acronym = clean_acronym
    career.academic_period_type = clean_period_type
    career.total_levels = clean_total_levels
    career.is_active = form_data.is_active
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_career_form(
            request,
            current_user,
            f"Editar {career.acronym}",
            "Corrige los campos indicados para actualizar la carrera.",
            f"/admin/carreras/{career.id}",
            form_data,
            "Guardar cambios",
            career,
            ["El nombre o la sigla ya pertenecen a otra carrera."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/carreras?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{career_id}/activar")
@academic_write
def career_activate(
    career_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    career.is_active = True
    db.commit()
    return RedirectResponse(url="/admin/carreras?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{career_id}/desactivar")
@academic_write
def career_deactivate(
    career_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    career.is_active = False
    db.commit()
    return RedirectResponse(url="/admin/carreras?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
