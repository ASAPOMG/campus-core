from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.admin.context import admin_context
from app.admin.groups import (
    SHIFT_LABELS,
    SECTION_LABELS,
    normalize_section,
    GroupFormData,
    GroupValidationError,
    form_data_from_group,
    normalize_spaces,
    validate_group_form,
)
from app.admin.models import Career, Group, StudyPlan
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.admin.academic_protection import http_history_guard, protect_group
from app.core.templates import templates


router = APIRouter(prefix="/admin/grupos", tags=["groups"])

GroupSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Grupo creado correctamente.",
    "updated": "Grupo actualizado correctamente.",
    "activated": "Grupo activado correctamente.",
    "deactivated": "Grupo desactivado correctamente.",
}


def get_group_or_404(db: Session, group_id: int) -> Group:
    group = db.get(Group, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grupo no encontrado.")
    return group


def active_careers(db: Session) -> list[Career]:
    return db.scalars(
        select(Career).where(Career.is_active.is_(True)).order_by(Career.acronym.asc())
    ).all()


def render_group_form(
    request: Request,
    current_user: User,
    form_title: str,
    form_description: str,
    form_action: str,
    form_data: GroupFormData,
    submit_label: str,
    group: Group | None,
    db: Session,
    errors: list[str] | None = None,
    response_status: int = status.HTTP_200_OK,
):
    careers = active_careers(db)
    current_career = db.get(Career, int(form_data.career_id)) if form_data.career_id.isdigit() else None
    has_active_plan = bool(
        current_career
        and db.scalar(
            select(StudyPlan.id).where(
                StudyPlan.career_id == current_career.id,
                StudyPlan.is_active.is_(True),
            )
        )
    )
    return templates.TemplateResponse(
        "group_form.html",
        admin_context(
            request,
            current_user,
            form_title=form_title,
            form_description=form_description,
            form_action=form_action,
            form_data=form_data,
            submit_label=submit_label,
            group=group,
            careers=careers,
            shift_labels=SHIFT_LABELS,
            section_labels=SECTION_LABELS,
            max_levels=max((career.total_levels for career in careers), default=1),
            current_career=current_career,
            has_active_plan=has_active_plan,
            errors=errors or [],
        ),
        status_code=response_status,
    )


@router.get("", response_class=HTMLResponse)
def group_list(
    request: Request,
    search: str = Query(default="", max_length=80),
    career_id: str = Query(default="", max_length=20),
    success: GroupSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    normalized_search = normalize_spaces(search).upper()
    group_query = select(Group).options(joinedload(Group.career))
    if normalized_search:
        group_query = group_query.where(func.upper(Group.code).contains(normalized_search))
    if career_id.isdigit():
        group_query = group_query.where(Group.career_id == int(career_id))
    groups = db.scalars(
        group_query.order_by(Group.is_active.desc(), Group.code.asc())
    ).unique().all()
    return templates.TemplateResponse(
        "group_list.html",
        admin_context(
            request,
            current_user,
            groups=groups,
            careers=db.scalars(select(Career).order_by(Career.acronym.asc())).all(),
            selected_career_id=career_id if career_id.isdigit() else "",
            active_groups=db.scalar(
                select(func.count()).select_from(Group).where(Group.is_active.is_(True))
            ) or 0,
            search=normalized_search,
            shift_labels=SHIFT_LABELS,
            section_labels=SECTION_LABELS,
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/nuevo", response_class=HTMLResponse)
def group_create_form(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return render_group_form(
        request,
        current_user,
        "Nuevo grupo",
        "Define una estructura académica reutilizable entre periodos, sin crear todavía carga académica.",
        "/admin/grupos",
        GroupFormData("", "", "TM", True),
        "Crear grupo",
        None,
        db,
    )


@router.post("")
@academic_write
def group_create(
    request: Request,
    career_id: str = Form(""),
    level_number: str = Form(""),
    shift: str = Form(""),
    section_code: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = GroupFormData(career_id, level_number, shift, is_active, normalize_section(section_code))
    try:
        career, clean_level, clean_shift, code = validate_group_form(db, form_data)
    except GroupValidationError as error:
        return render_group_form(
            request,
            current_user,
            "Nuevo grupo",
            "Corrige los campos indicados para registrar el grupo.",
            "/admin/grupos",
            form_data,
            "Crear grupo",
            None,
            db,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    db.add(
        Group(
            career_id=career.id,
            level_number=clean_level,
            shift=clean_shift,
            section_code=form_data.section_code,
            code=code,
            is_active=form_data.is_active,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_group_form(
            request,
            current_user,
            "Nuevo grupo",
            "Corrige los campos indicados para registrar el grupo.",
            "/admin/grupos",
            form_data,
            "Crear grupo",
            None,
            db,
            ["Ya existe un grupo con esa carrera, nivel o código."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/grupos?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/{group_id}/editar", response_class=HTMLResponse)
def group_edit_form(
    group_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    group = get_group_or_404(db, group_id)
    return render_group_form(
        request,
        current_user,
        f"Editar {group.code}",
        "Actualiza la estructura del grupo sin eliminar el historial institucional.",
        f"/admin/grupos/{group.id}",
        form_data_from_group(group),
        "Guardar cambios",
        group,
        db,
    )


@router.post("/{group_id}")
@academic_write
def group_update(
    group_id: int,
    request: Request,
    career_id: str = Form(""),
    level_number: str = Form(""),
    shift: str = Form(""),
    section_code: str | None = Form(None),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    group = get_group_or_404(db, group_id)
    form_data = GroupFormData(career_id, level_number, shift, is_active, group.section_code if section_code is None else normalize_section(section_code))
    try:
        career, clean_level, clean_shift, code = validate_group_form(db, form_data, group.id)
    except GroupValidationError as error:
        return render_group_form(
            request,
            current_user,
            f"Editar {group.code}",
            "Corrige los campos indicados para actualizar el grupo.",
            f"/admin/grupos/{group.id}",
            form_data,
            "Guardar cambios",
            group,
            db,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    # A descriptive career acronym change must not regenerate historic group IDs.
    if (career.id, clean_level, clean_shift, form_data.section_code) == (group.career_id, group.level_number, group.shift, group.section_code):
        code = group.code
    http_history_guard(protect_group, db, group, career_id=career.id, level_number=clean_level, shift=clean_shift, code=code, section_code=form_data.section_code)
    group.career_id = career.id
    group.level_number = clean_level
    group.section_code = form_data.section_code
    group.shift = clean_shift
    group.code = code
    group.is_active = form_data.is_active
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_group_form(
            request,
            current_user,
            f"Editar {group.code}",
            "Corrige los campos indicados para actualizar el grupo.",
            f"/admin/grupos/{group.id}",
            form_data,
            "Guardar cambios",
            group,
            db,
            ["Ya existe un grupo con esa carrera, nivel o código."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/grupos?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{group_id}/activar")
@academic_write
def group_activate(
    group_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    group = get_group_or_404(db, group_id)
    group.is_active = True
    db.commit()
    return RedirectResponse(url="/admin/grupos?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{group_id}/desactivar")
@academic_write
def group_deactivate(
    group_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    group = get_group_or_404(db, group_id)
    group.is_active = False
    db.commit()
    return RedirectResponse(url="/admin/grupos?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
