from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.admin.context import admin_context
from app.admin.groups import academic_level_label
from app.admin.period_groups import (
    PeriodGroupFormData,
    PeriodGroupValidationError,
    form_data_from_period_group,
    validate_period_group_form,
    validate_student_count,
)
from app.admin.models import AcademicPeriod, Career, Group, PeriodGroup
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates


router = APIRouter(prefix="/admin/grupos-periodo", tags=["period-groups"])

PeriodGroupSuccess = Literal["created", "updated", "activated", "deactivated"]
SUCCESS_MESSAGES = {
    "created": "Grupo por periodo creado correctamente.",
    "updated": "Grupo por periodo actualizado correctamente.",
    "activated": "Grupo por periodo activado correctamente.",
    "deactivated": "Grupo por periodo desactivado correctamente.",
}


def get_period_group_or_404(db: Session, period_group_id: int) -> PeriodGroup:
    period_group = db.get(PeriodGroup, period_group_id)
    if period_group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grupo por periodo no encontrado.")
    return period_group


def active_period(db: Session) -> AcademicPeriod | None:
    return db.scalar(
        select(AcademicPeriod)
        .where(AcademicPeriod.is_active.is_(True))
        .order_by(AcademicPeriod.start_date.desc())
    )


def active_groups(db: Session) -> list[Group]:
    return db.scalars(
        select(Group).options(joinedload(Group.career)).where(Group.is_active.is_(True)).order_by(Group.code.asc())
    ).unique().all()


def render_period_group_form(
    request: Request,
    current_user: User,
    form_title: str,
    form_description: str,
    form_action: str,
    form_data: PeriodGroupFormData,
    submit_label: str,
    period_group: PeriodGroup | None,
    db: Session,
    errors: list[str] | None = None,
    response_status: int = status.HTTP_200_OK,
):
    current_period = active_period(db)
    selectable_groups = active_groups(db)
    return templates.TemplateResponse(
        "period_group_form.html",
        admin_context(
            request,
            current_user,
            form_title=form_title,
            form_description=form_description,
            form_action=form_action,
            form_data=form_data,
            submit_label=submit_label,
            period_group=period_group,
            active_period=current_period,
            groups=selectable_groups,
            can_create=bool(current_period and selectable_groups),
            errors=errors or [],
        ),
        status_code=response_status,
    )


@router.get("", response_class=HTMLResponse)
def period_group_list(
    request: Request,
    search: str = Query(default="", max_length=80),
    period_id: str = Query(default="", max_length=20),
    career_id: str = Query(default="", max_length=20),
    success: PeriodGroupSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    normalized_search = " ".join(search.split()).upper()
    query = select(PeriodGroup).join(PeriodGroup.period).join(PeriodGroup.group).options(
        joinedload(PeriodGroup.period),
        joinedload(PeriodGroup.group).joinedload(Group.career),
    )
    if normalized_search:
        query = query.where(func.upper(Group.code).contains(normalized_search))
    if period_id.isdigit():
        query = query.where(PeriodGroup.period_id == int(period_id))
    if career_id.isdigit():
        query = query.where(Group.career_id == int(career_id))
    period_groups = db.scalars(
        query.order_by(PeriodGroup.is_active.desc(), AcademicPeriod.start_date.desc(), Group.code.asc())
    ).unique().all()
    return templates.TemplateResponse(
        "period_group_list.html",
        admin_context(
            request,
            current_user,
            period_groups=period_groups,
            periods=db.scalars(select(AcademicPeriod).order_by(AcademicPeriod.start_date.desc())).all(),
            careers=db.scalars(select(Career).order_by(Career.acronym.asc())).all(),
            selected_period_id=period_id if period_id.isdigit() else "",
            selected_career_id=career_id if career_id.isdigit() else "",
            search=normalized_search,
            active_count=db.scalar(
                select(func.count()).select_from(PeriodGroup).where(PeriodGroup.is_active.is_(True))
            ) or 0,
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
    )


@router.get("/nuevo", response_class=HTMLResponse)
def period_group_create_form(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_period = active_period(db)
    return render_period_group_form(
        request,
        current_user,
        "Nuevo grupo por periodo",
        "Registra la operación del grupo en el periodo activo y conserva sus datos históricos.",
        "/admin/grupos-periodo",
        PeriodGroupFormData(str(current_period.id) if current_period else "", "", "", True),
        "Crear grupo por periodo",
        None,
        db,
    )


@router.post("")
@academic_write
def period_group_create(
    request: Request,
    period_id: str = Form(""),
    group_id: str = Form(""),
    student_count: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    form_data = PeriodGroupFormData(period_id, group_id, student_count, is_active)
    try:
        period, group, clean_student_count = validate_period_group_form(db, form_data)
    except PeriodGroupValidationError as error:
        return render_period_group_form(
            request,
            current_user,
            "Nuevo grupo por periodo",
            "Corrige los campos indicados para registrar el grupo en el periodo.",
            "/admin/grupos-periodo",
            form_data,
            "Crear grupo por periodo",
            None,
            db,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )

    db.add(
        PeriodGroup(
            period_id=period.id,
            group_id=group.id,
            student_count=clean_student_count,
            is_active=form_data.is_active,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_period_group_form(
            request,
            current_user,
            "Nuevo grupo por periodo",
            "Corrige los campos indicados para registrar el grupo en el periodo.",
            "/admin/grupos-periodo",
            form_data,
            "Crear grupo por periodo",
            None,
            db,
            ["Ese grupo ya está registrado en el periodo seleccionado."],
            status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(url="/admin/grupos-periodo?success=created", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/{period_group_id}/editar", response_class=HTMLResponse)
def period_group_edit_form(
    period_group_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    return render_period_group_form(
        request,
        current_user,
        f"Editar {period_group.group.code} / {period_group.period.name}",
        "Actualiza la matrícula o el estado sin modificar la asociación histórica de grupo y periodo.",
        f"/admin/grupos-periodo/{period_group.id}",
        form_data_from_period_group(period_group),
        "Guardar cambios",
        period_group,
        db,
    )


@router.post("/{period_group_id}")
@academic_write
def period_group_update(
    period_group_id: int,
    request: Request,
    student_count: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    try:
        period_group.student_count = validate_student_count(student_count)
    except PeriodGroupValidationError as error:
        form_data = form_data_from_period_group(period_group)
        form_data.student_count = student_count
        form_data.is_active = is_active
        return render_period_group_form(
            request,
            current_user,
            f"Editar {period_group.group.code} / {period_group.period.name}",
            "Corrige la cantidad de alumnos para actualizar el registro histórico.",
            f"/admin/grupos-periodo/{period_group.id}",
            form_data,
            "Guardar cambios",
            period_group,
            db,
            error.errors,
            status.HTTP_400_BAD_REQUEST,
        )
    period_group.is_active = is_active
    db.commit()
    return RedirectResponse(url="/admin/grupos-periodo?success=updated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{period_group_id}/activar")
@academic_write
def period_group_activate(
    period_group_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    period_group.is_active = True
    db.commit()
    return RedirectResponse(url="/admin/grupos-periodo?success=activated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/{period_group_id}/desactivar")
@academic_write
def period_group_deactivate(
    period_group_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    period_group.is_active = False
    db.commit()
    return RedirectResponse(url="/admin/grupos-periodo?success=deactivated", status_code=status.HTTP_303_SEE_OTHER)
