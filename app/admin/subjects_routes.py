from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.context import admin_context
from app.admin.models import Subject
from app.admin.subjects import (
    SubjectFormData,
    SubjectValidationError,
    form_data_from_subject,
    normalize_spaces,
    validate_subject_form,
)
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates


router = APIRouter(prefix="/admin/materias", tags=["subjects"])

SubjectSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Materia creada correctamente.",
    "updated": "Materia actualizada correctamente.",
    "activated": "Materia activada correctamente.",
    "deactivated": "Materia desactivada correctamente.",
}


def get_subject_or_404(db: Session, subject_id: int) -> Subject:
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Materia no encontrada.")
    return subject


def render_subject_form(
    request: Request,
    current_user: User,
    form_title: str,
    form_description: str,
    form_action: str,
    form_data: SubjectFormData,
    submit_label: str,
    subject: Subject | None,
    errors: list[str] | None = None,
    response_status: int = status.HTTP_200_OK,
):
    return templates.TemplateResponse(
        "subject_form.html",
        admin_context(
            request,
            current_user,
            form_title=form_title,
            form_description=form_description,
            form_action=form_action,
            form_data=form_data,
            errors=errors or [],
            submit_label=submit_label,
            subject=subject,
        ),
        status_code=response_status,
    )


@router.get("", response_class=HTMLResponse)
def subject_list(
    request: Request,
    search: str = Query(default="", max_length=160),
    success: SubjectSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    normalized_search = normalize_spaces(search)
    subject_query = select(Subject)
    if normalized_search:
        subject_query = subject_query.where(func.lower(Subject.name).contains(normalized_search.casefold()))
    subjects = db.scalars(subject_query.order_by(Subject.is_active.desc(), Subject.name.asc())).all()
    return templates.TemplateResponse(
        "subject_list.html",
        admin_context(
            request,
            current_user,
            subjects=subjects,
            active_subjects=db.scalar(
                select(func.count()).select_from(Subject).where(Subject.is_active.is_(True))
            ) or 0,
            search=normalized_search,
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/nueva", response_class=HTMLResponse)
def subject_create_form(request: Request, current_user: User = Depends(get_current_user)):
    return render_subject_form(
        request,
        current_user,
        "Nueva materia",
        "Registra una materia institucional reutilizable entre distintos planes de estudio.",
        "/admin/materias",
        SubjectFormData("", "", True),
        "Crear materia",
        None,
    )


@router.post("")
@academic_write
def subject_create(
    request: Request,
    name: str = Form(""),
    code: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = SubjectFormData(name, code, is_active)
    try:
        clean_name, clean_code = validate_subject_form(db, form_data)
    except SubjectValidationError as error:
        return render_subject_form(
            request,
            current_user,
            "Nueva materia",
            "Corrige los campos indicados para registrar la materia.",
            "/admin/materias",
            form_data,
            "Crear materia",
            None,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    db.add(Subject(name=clean_name, code=clean_code, is_active=form_data.is_active))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_subject_form(
            request,
            current_user,
            "Nueva materia",
            "Corrige los campos indicados para registrar la materia.",
            "/admin/materias",
            form_data,
            "Crear materia",
            None,
            ["Ya existe una materia con ese nombre."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/materias?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/{subject_id}/editar", response_class=HTMLResponse)
def subject_edit_form(
    subject_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subject = get_subject_or_404(db, subject_id)
    return render_subject_form(
        request,
        current_user,
        f"Editar {subject.name}",
        "Actualiza la materia sin eliminar su disponibilidad en los planes institucionales.",
        f"/admin/materias/{subject.id}",
        form_data_from_subject(subject),
        "Guardar cambios",
        subject,
    )


@router.post("/{subject_id}")
@academic_write
def subject_update(
    subject_id: int,
    request: Request,
    name: str = Form(""),
    code: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subject = get_subject_or_404(db, subject_id)
    form_data = SubjectFormData(name, code, is_active)
    try:
        clean_name, clean_code = validate_subject_form(db, form_data, subject.id)
    except SubjectValidationError as error:
        return render_subject_form(
            request,
            current_user,
            f"Editar {subject.name}",
            "Corrige los campos indicados para actualizar la materia.",
            f"/admin/materias/{subject.id}",
            form_data,
            "Guardar cambios",
            subject,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    subject.name = clean_name
    subject.code = clean_code
    subject.is_active = form_data.is_active
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_subject_form(
            request,
            current_user,
            f"Editar {subject.name}",
            "Corrige los campos indicados para actualizar la materia.",
            f"/admin/materias/{subject.id}",
            form_data,
            "Guardar cambios",
            subject,
            ["Ya existe una materia con ese nombre."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/materias?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{subject_id}/activar")
@academic_write
def subject_activate(
    subject_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    subject = get_subject_or_404(db, subject_id)
    subject.is_active = True
    db.commit()
    return RedirectResponse(url="/admin/materias?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{subject_id}/desactivar")
@academic_write
def subject_deactivate(
    subject_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    subject = get_subject_or_404(db, subject_id)
    subject.is_active = False
    db.commit()
    return RedirectResponse(url="/admin/materias?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
