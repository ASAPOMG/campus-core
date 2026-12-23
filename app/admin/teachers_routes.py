from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.context import admin_context
from app.admin.models import Teacher
from app.admin.teachers import (
    TeacherFormData,
    TeacherValidationError,
    form_data_from_teacher,
    normalize_spaces,
    validate_teacher_form,
)
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates


router = APIRouter(prefix="/admin/docentes", tags=["teachers"])

TeacherSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Docente creado correctamente.",
    "updated": "Docente actualizado correctamente.",
    "activated": "Docente activado correctamente.",
    "deactivated": "Docente desactivado correctamente.",
}


def get_teacher_or_404(db: Session, teacher_id: int) -> Teacher:
    teacher = db.get(Teacher, teacher_id)
    if teacher is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Docente no encontrado.")
    return teacher


def render_teacher_form(
    request: Request,
    current_user: User,
    form_title: str,
    form_description: str,
    form_action: str,
    form_data: TeacherFormData,
    submit_label: str,
    teacher: Teacher | None,
    errors: list[str] | None = None,
    response_status: int = status.HTTP_200_OK,
):
    return templates.TemplateResponse(
        "teacher_form.html",
        admin_context(
            request,
            current_user,
            form_title=form_title,
            form_description=form_description,
            form_action=form_action,
            form_data=form_data,
            errors=errors or [],
            submit_label=submit_label,
            teacher=teacher,
        ),
        status_code=response_status,
    )


@router.get("", response_class=HTMLResponse)
def teacher_list(
    request: Request,
    search: str = Query(default="", max_length=160),
    success: TeacherSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    normalized_search = normalize_spaces(search)
    teacher_query = select(Teacher)
    if normalized_search:
        teacher_query = teacher_query.where(
            func.lower(Teacher.full_name).contains(normalized_search.casefold())
        )
    teachers = db.scalars(
        teacher_query.order_by(Teacher.is_active.desc(), Teacher.full_name.asc())
    ).all()
    return templates.TemplateResponse(
        "teacher_list.html",
        admin_context(
            request,
            current_user,
            teachers=teachers,
            active_teachers=db.scalar(
                select(func.count()).select_from(Teacher).where(Teacher.is_active.is_(True))
            ) or 0,
            search=normalized_search,
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/nuevo", response_class=HTMLResponse)
def teacher_create_form(request: Request, current_user: User = Depends(get_current_user)):
    return render_teacher_form(
        request,
        current_user,
        "Nuevo docente",
        "Registra el nombre institucional completo para reutilizarlo en futuras cargas académicas.",
        "/admin/docentes",
        TeacherFormData("", True),
        "Crear docente",
        None,
    )


@router.post("")
@academic_write
def teacher_create(
    request: Request,
    full_name: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = TeacherFormData(full_name, is_active)
    try:
        clean_full_name = validate_teacher_form(db, form_data)
    except TeacherValidationError as error:
        return render_teacher_form(
            request,
            current_user,
            "Nuevo docente",
            "Corrige los campos indicados para registrar el docente.",
            "/admin/docentes",
            form_data,
            "Crear docente",
            None,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    db.add(Teacher(full_name=clean_full_name, is_active=form_data.is_active))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_teacher_form(
            request,
            current_user,
            "Nuevo docente",
            "Corrige los campos indicados para registrar el docente.",
            "/admin/docentes",
            form_data,
            "Crear docente",
            None,
            ["Ya existe un docente con ese nombre."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/docentes?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/{teacher_id}/editar", response_class=HTMLResponse)
def teacher_edit_form(
    teacher_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    teacher = get_teacher_or_404(db, teacher_id)
    return render_teacher_form(
        request,
        current_user,
        f"Editar {teacher.full_name}",
        "Actualiza el registro sin eliminar el historial institucional.",
        f"/admin/docentes/{teacher.id}",
        form_data_from_teacher(teacher),
        "Guardar cambios",
        teacher,
    )


@router.post("/{teacher_id}")
@academic_write
def teacher_update(
    teacher_id: int,
    request: Request,
    full_name: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    teacher = get_teacher_or_404(db, teacher_id)
    form_data = TeacherFormData(full_name, is_active)
    try:
        clean_full_name = validate_teacher_form(db, form_data, teacher.id)
    except TeacherValidationError as error:
        return render_teacher_form(
            request,
            current_user,
            f"Editar {teacher.full_name}",
            "Corrige los campos indicados para actualizar el docente.",
            f"/admin/docentes/{teacher.id}",
            form_data,
            "Guardar cambios",
            teacher,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    teacher.full_name = clean_full_name
    teacher.is_active = form_data.is_active
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_teacher_form(
            request,
            current_user,
            f"Editar {teacher.full_name}",
            "Corrige los campos indicados para actualizar el docente.",
            f"/admin/docentes/{teacher.id}",
            form_data,
            "Guardar cambios",
            teacher,
            ["Ya existe un docente con ese nombre."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/docentes?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{teacher_id}/activar")
@academic_write
def teacher_activate(
    teacher_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    teacher = get_teacher_or_404(db, teacher_id)
    teacher.is_active = True
    db.commit()
    return RedirectResponse(url="/admin/docentes?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{teacher_id}/desactivar")
@academic_write
def teacher_deactivate(
    teacher_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    teacher = get_teacher_or_404(db, teacher_id)
    teacher.is_active = False
    db.commit()
    return RedirectResponse(url="/admin/docentes?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
