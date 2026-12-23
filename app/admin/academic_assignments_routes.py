from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.admin.academic_assignments import (
    AcademicAssignmentError,
    assignment_status,
    get_assignment_or_404,
    prepare_academic_assignments,
    summarize_period_group,
    validate_assignment_update,
    update_academic_assignment,
)
from app.admin.context import admin_context
from app.admin.models import AcademicAssignment, AcademicPeriod, Career, EvaluationResponse, Group, PeriodGroup, Teacher
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates


router = APIRouter(prefix="/admin/carga-academica", tags=["academic-assignments"])

LoadSuccess = Literal["prepared", "updated"]
SUCCESS_MESSAGES = {
    "prepared": "Carga académica preparada correctamente desde el Plan de Estudios.",
    "updated": "Asignación académica actualizada correctamente.",
}


def get_period_group_or_404(db: Session, period_group_id: int) -> PeriodGroup:
    period_group = db.scalar(
        select(PeriodGroup)
        .options(joinedload(PeriodGroup.period), joinedload(PeriodGroup.group).joinedload(Group.career))
        .where(PeriodGroup.id == period_group_id)
    )
    if period_group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grupo por periodo no encontrado.")
    return period_group


def render_load_detail(
    request: Request,
    current_user: User,
    db: Session,
    period_group: PeriodGroup,
    errors: list[str] | None = None,
    success: LoadSuccess | None = None,
):
    assignments = db.scalars(
        select(AcademicAssignment)
        .options(joinedload(AcademicAssignment.subject), joinedload(AcademicAssignment.teacher))
        .where(AcademicAssignment.period_group_id == period_group.id)
        .order_by(AcademicAssignment.subject_id.asc())
    ).all()
    teachers = db.scalars(select(Teacher).order_by(Teacher.full_name.asc())).all()
    return templates.TemplateResponse(
        "academic_assignment_detail.html",
        admin_context(
            request,
            current_user,
            period_group=period_group,
            assignments=assignments,
            teachers=teachers,
            summary=summarize_period_group(db, period_group),
            status_for=assignment_status,
            can_prepare=period_group.period.is_active and period_group.group.is_active,
            errors=errors or [],
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
        status_code=status.HTTP_400_BAD_REQUEST if errors else status.HTTP_200_OK,
    )


@router.get("", response_class=HTMLResponse)
def academic_assignment_list(
    request: Request,
    search: str = Query(default="", max_length=80),
    period_id: str = Query(default="", max_length=20),
    career_id: str = Query(default="", max_length=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    normalized_search = " ".join(search.split()).upper()
    query = (
        select(PeriodGroup)
        .join(PeriodGroup.period)
        .join(PeriodGroup.group)
        .options(joinedload(PeriodGroup.period), joinedload(PeriodGroup.group).joinedload(Group.career))
    )
    if normalized_search:
        query = query.where(func.upper(Group.code).contains(normalized_search))
    if period_id.isdigit():
        query = query.where(PeriodGroup.period_id == int(period_id))
    if career_id.isdigit():
        query = query.where(Group.career_id == int(career_id))
    period_groups = db.scalars(
        query.order_by(PeriodGroup.period_id.desc(), Group.code.asc())
    ).unique().all()
    load_items = [(period_group, summarize_period_group(db, period_group)) for period_group in period_groups]
    return templates.TemplateResponse(
        "academic_assignment_list.html",
        admin_context(
            request,
            current_user,
            load_items=load_items,
            periods=db.scalars(select(AcademicPeriod).order_by(AcademicPeriod.start_date.desc())).all(),
            careers=db.scalars(select(Career).order_by(Career.acronym.asc())).all(),
            selected_period_id=period_id if period_id.isdigit() else "",
            selected_career_id=career_id if career_id.isdigit() else "",
            search=normalized_search,
        ),
    )


@router.get("/{period_group_id}", response_class=HTMLResponse)
def academic_assignment_detail(
    period_group_id: int,
    request: Request,
    success: LoadSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return render_load_detail(
        request,
        current_user,
        db,
        get_period_group_or_404(db, period_group_id),
        success=success,
    )


@router.post("/{period_group_id}/preparar")
@academic_write
def prepare_load(
    period_group_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    try:
        prepare_academic_assignments(db, period_group)
        db.commit()
    except AcademicAssignmentError as error:
        db.rollback()
        return render_load_detail(request, current_user, db, period_group, error.errors)
    except IntegrityError:
        db.rollback()
        return render_load_detail(
            request,
            current_user,
            db,
            period_group,
            ["No se pudo preparar la carga académica. Inténtalo de nuevo."],
        )
    return RedirectResponse(
        url=f"/admin/carga-academica/{period_group.id}?success=prepared",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/{period_group_id}/asignaciones/{assignment_id}")
@academic_write
def update_assignment(
    period_group_id: int,
    assignment_id: int,
    request: Request,
    teacher_id: str = Form(""),
    weekly_hours: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    period_group = get_period_group_or_404(db, period_group_id)
    assignment = get_assignment_or_404(db, assignment_id, period_group.id)
    if assignment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asignación académica no encontrada.")
    try:
        update_academic_assignment(db, assignment.id, teacher_id=teacher_id,
            weekly_hours=weekly_hours or None, is_active=is_active,
            expected_group_id=period_group.id, permissions=request.state.permissions)
    except AcademicAssignmentError as error:
        db.rollback()
        return render_load_detail(request, current_user, db, period_group, error.errors)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_load_detail(
            request,
            current_user,
            db,
            period_group,
            ["No se pudo actualizar la asignación académica."],
        )
    return RedirectResponse(
        url=f"/admin/carga-academica/{period_group.id}?success=updated",
        status_code=status.HTTP_303_SEE_OTHER,
    )
