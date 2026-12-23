from app.core.academic_locks import academic_write
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.admin.context import admin_context
from app.admin.models import Career, StudyPlan, StudyPlanSubject, Subject
from app.admin.study_plans import (
    StudyPlanValidationError,
    get_active_study_plan,
    group_plan_subjects,
    next_display_order,
    period_term,
    validate_plan_subject,
    validate_study_plan_name,
)
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates


router = APIRouter(prefix="/admin/planes-estudio", tags=["study-plans"])

PlanSuccess = Literal["created", "subject_added", "subject_moved", "subject_removed"]
SUCCESS_MESSAGES = {
    "created": "Plan de estudios creado correctamente.",
    "subject_added": "Materia agregada al plan correctamente.",
    "subject_moved": "Materia actualizada correctamente.",
    "subject_removed": "Materia retirada del plan correctamente.",
}


def get_career_or_404(db: Session, career_id: int) -> Career:
    career = db.get(Career, career_id)
    if career is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Carrera no encontrada.")
    return career


def get_assignment_or_404(db: Session, assignment_id: int, study_plan_id: int) -> StudyPlanSubject:
    assignment = db.get(StudyPlanSubject, assignment_id)
    if assignment is None or assignment.study_plan_id != study_plan_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Materia del plan no encontrada.")
    return assignment


def render_plan_detail(
    request: Request,
    current_user: User,
    db: Session,
    career: Career,
    errors: list[str] | None = None,
    success: PlanSuccess | None = None,
):
    study_plan = db.scalar(
        select(StudyPlan)
        .options(selectinload(StudyPlan.subjects).selectinload(StudyPlanSubject.subject))
        .where(StudyPlan.career_id == career.id, StudyPlan.is_active.is_(True))
    )
    return templates.TemplateResponse(
        "study_plan_detail.html",
        admin_context(
            request,
            current_user,
            career=career,
            study_plan=study_plan,
            grouped_levels=group_plan_subjects(study_plan, career.total_levels) if study_plan else {},
            level_term=period_term(career),
            active_subjects=db.scalars(
                select(Subject).where(Subject.is_active.is_(True)).order_by(Subject.name.asc())
            ).all(),
            errors=errors or [],
            success_message=SUCCESS_MESSAGES.get(success) if success else None,
        ),
        status_code=status.HTTP_400_BAD_REQUEST if errors else status.HTTP_200_OK,
    )


@router.get("", response_class=HTMLResponse)
def study_plan_list(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    careers = db.scalars(select(Career).order_by(Career.is_active.desc(), Career.name.asc())).all()
    active_plan_career_ids = set(
        db.scalars(select(StudyPlan.career_id).where(StudyPlan.is_active.is_(True))).all()
    )
    return templates.TemplateResponse(
        "study_plan_list.html",
        admin_context(
            request,
            current_user,
            careers=careers,
            active_plan_career_ids=active_plan_career_ids,
        ),
    )


@router.get("/{career_id}", response_class=HTMLResponse)
def study_plan_detail(
    career_id: int,
    request: Request,
    success: PlanSuccess | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return render_plan_detail(request, current_user, db, get_career_or_404(db, career_id), success=success)


@router.post("/{career_id}")
@academic_write
def study_plan_create(
    career_id: int,
    request: Request,
    name: str = Form("Plan vigente"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    if get_active_study_plan(db, career.id) is not None:
        return render_plan_detail(
            request, current_user, db, career, ["La carrera ya tiene un plan activo." ]
        )
    try:
        clean_name = validate_study_plan_name(db, career.id, name)
    except StudyPlanValidationError as error:
        return render_plan_detail(request, current_user, db, career, error.errors)

    db.add(StudyPlan(career_id=career.id, name=clean_name, is_active=True))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_plan_detail(request, current_user, db, career, ["No se pudo crear el plan solicitado."])
    return RedirectResponse(
        url=f"/admin/planes-estudio/{career.id}?success=created", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/{career_id}/materias")
@academic_write
def study_plan_add_subject(
    career_id: int,
    request: Request,
    subject_id: int = Form(...),
    level_number: str = Form(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    study_plan = get_active_study_plan(db, career.id)
    if study_plan is None:
        return render_plan_detail(request, current_user, db, career, ["Crea primero un plan de estudios activo."])
    try:
        subject, clean_level_number = validate_plan_subject(
            db, career, study_plan, subject_id, level_number
        )
    except StudyPlanValidationError as error:
        return render_plan_detail(request, current_user, db, career, error.errors)

    db.add(
        StudyPlanSubject(
            study_plan_id=study_plan.id,
            subject_id=subject.id,
            level_number=clean_level_number,
            display_order=next_display_order(db, study_plan.id, clean_level_number),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_plan_detail(request, current_user, db, career, ["La materia ya está registrada en ese nivel."])
    return RedirectResponse(
        url=f"/admin/planes-estudio/{career.id}?success=subject_added", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/{career_id}/materias/{assignment_id}/nivel")
@academic_write
def study_plan_move_subject(
    career_id: int,
    assignment_id: int,
    request: Request,
    level_number: str = Form(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    study_plan = get_active_study_plan(db, career.id)
    if study_plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan activo no encontrado.")
    assignment = get_assignment_or_404(db, assignment_id, study_plan.id)
    try:
        _, clean_level_number = validate_plan_subject(
            db, career, study_plan, assignment.subject_id, level_number, assignment.id
        )
    except StudyPlanValidationError as error:
        return render_plan_detail(request, current_user, db, career, error.errors)

    if assignment.level_number != clean_level_number:
        assignment.level_number = clean_level_number
        assignment.display_order = next_display_order(db, study_plan.id, clean_level_number)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render_plan_detail(request, current_user, db, career, ["No se pudo cambiar el nivel de la materia."])
    return RedirectResponse(
        url=f"/admin/planes-estudio/{career.id}?success=subject_moved", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/{career_id}/materias/{assignment_id}/quitar")
@academic_write
def study_plan_remove_subject(
    career_id: int,
    assignment_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    career = get_career_or_404(db, career_id)
    study_plan = get_active_study_plan(db, career.id)
    if study_plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan activo no encontrado.")
    db.delete(get_assignment_or_404(db, assignment_id, study_plan.id))
    db.commit()
    return RedirectResponse(
        url=f"/admin/planes-estudio/{career.id}?success=subject_removed", status_code=status.HTTP_303_SEE_OTHER
    )
