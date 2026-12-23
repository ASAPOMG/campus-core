import os
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.admin.models import EvaluationDimension, EvaluationScaleOption
from app.auth.models import User
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import create_public_evaluation_csrf_token, verify_public_evaluation_csrf_token
from app.core.templates import templates
from app.evaluation.service import (
    AnswerValidationError, CaptureConflict, EvaluationError, SESSION_COMPLETED, SESSION_EXPIRED, SESSION_IN_PROGRESS, SESSION_PREPARED,
    complete_public_session, first_incomplete_response_id, get_public_session,
    questions_for_response, response_is_complete, save_response_answers, session_responses,
    start_public_session, lock_response, response_state_token,
)
from app.evaluation import subject_comments


router = APIRouter(tags=["evaluation"])
from app.evaluation.participation_routes import public_router as participation_router, admin_router as participation_admin_router
from app.evaluation.participation_models import ParticipationAttempt
from app.evaluation.institutional_models import Coordinator, SessionExtension
from app.evaluation.institutional import (
    coordinator_response, coordinator_questions, coordinator_answers, coordinator_complete,
    coordinator_state, save_coordinator, valid_options, extension_state,
)
router.include_router(participation_router)
router.include_router(participation_admin_router)
from app.evaluation.campaign_groups_routes import router as campaign_groups_router
router.include_router(campaign_groups_router)


def public_unavailable(request: Request, message: str, response_status: int = status.HTTP_410_GONE, reload_url: str | None = None):
    return templates.TemplateResponse(
        "evaluation_public_unavailable.html",
        {"request": request, "app_name": settings.app_name, "message": message, "reload_url": reload_url},
        status_code=response_status,
    )


def public_csrf_error(request: Request):
    return public_unavailable(
        request,
        "No se pudo validar la solicitud. Regresa a la evaluación e inténtalo de nuevo.",
        status.HTTP_403_FORBIDDEN,
    )


def valid_public_csrf(token: str, submitted: str) -> bool:
    return submitted.isascii() and verify_public_evaluation_csrf_token(token, submitted)


def next_destination(db, session, token):
    response_id=first_incomplete_response_id(db,session)
    if response_id:
        return f"/evaluar/s/{token}/respuestas/{response_id}"
    response=coordinator_response(db,session)
    if response and not coordinator_complete(db,response):
        return f"/evaluar/s/{token}/coordinacion/{response.id}"
    return f"/evaluar/s/{token}/resumen"


async def public_form(request: Request):
    return await request.form()


def render_assignment(request: Request, db: Session, session, token: str, response_id: int,
                      errors: list[str] | None = None, submitted_answers: dict[int, str] | None = None,
                      submitted_subject_comment: str | None = None):
    responses = session_responses(db, session)
    response = lock_response(db, session, response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Asignación no disponible para esta sesión.")
    position = next(index for index, item in enumerate(responses, 1) if item.id == response.id)
    questions = questions_for_response(db, response)
    subject = subject_comments.validate_context(db, session, response)
    subject_contract = subject_comments.session_contract(db, session)
    dimensions = {
        item.id: item
        for item in db.scalars(
            select(EvaluationDimension).where(
                EvaluationDimension.instrument_version_id == response.instrument_version_id
            )
        ).all()
    }
    options_by_scale: dict[int, list[EvaluationScaleOption]] = {}
    scale_ids = [question.scale_id for question in questions if question.scale_id is not None]
    if scale_ids:
        for option in db.scalars(
            select(EvaluationScaleOption)
            .where(
                EvaluationScaleOption.scale_id.in_(scale_ids),
                EvaluationScaleOption.is_active.is_(True),
            )
            .order_by(
                EvaluationScaleOption.scale_id,
                EvaluationScaleOption.display_order,
                EvaluationScaleOption.id,
            )
        ).all():
            options_by_scale.setdefault(option.scale_id, []).append(option)
    answer_values = {
        answer.question_id: str(answer.scale_option_id) if answer.scale_option_id is not None else answer.text_value or ""
        for answer in response.answers
    }
    if submitted_answers is not None:
        # This path follows field validation while retaining the session/response locks.
        # Never fall back to old answers for missing or invalid submitted fields.
        answer_values = {}
        for question in questions:
            value = submitted_answers.get(question.id, "").strip()
            if question.question_type == "SCALE":
                allowed = {str(option.id) for option in options_by_scale.get(question.scale_id, [])}
                try:
                    selected = str(int(value)) if value.isdigit() else ""
                except ValueError:
                    selected = ""
                if selected in allowed:
                    answer_values[question.id] = selected
            elif question.question_type == "OPEN_TEXT" and len(value) <= 2000:
                answer_values[question.id] = value
    return templates.TemplateResponse(
        "evaluation_public_assignment.html",
        {
            "request": request, "app_name": settings.app_name, "session": session, "token": token,
            "public_csrf_token": create_public_evaluation_csrf_token(token), "response": response,
            "assignment": subject_comments.assignment_view(response), "questions": questions,
            "context_group": subject.context_snapshot['group'] if subject else session.period_group.group.code,
            "subject_comment_enabled": subject is not None,
            "subject_comment_label": subject_comments.LABEL,
            "subject_comment_value": (submitted_subject_comment.replace('\x00', '')[:4000]
                if submitted_subject_comment is not None else (subject.comment or '' if subject else '')),
            "subject_comment_notice": subject_contract.notice_text if subject_contract else '',
            "dimensions": dimensions,
            "options_by_scale": options_by_scale,
            "answer_values": answer_values,
            "position": position, "total": len(responses), "errors": errors or [],
            "state_token": response_state_token(response),
            "previous_id": responses[position - 2].id if position > 1 else None,
            "next_id": responses[position].id if position < len(responses) else None,
        },
        status_code=status.HTTP_400_BAD_REQUEST if errors else status.HTTP_200_OK,
    )


def lookup_session(db: Session, token: str, *, for_start: bool = False):
    session = get_public_session(db, token, for_start=for_start)
    if session is not None and session.status == SESSION_EXPIRED:
        db.commit()
    return session


def settle_error(db: Session, session) -> None:
    if session is not None and session.status == SESSION_EXPIRED:
        db.commit()
    else:
        db.rollback()


@router.get("/evaluation", response_class=HTMLResponse)
def evaluation_home(request: Request, current_user: User = Depends(get_current_user)):
    return templates.TemplateResponse(
        "evaluation.html", {"request": request, "app_name": settings.app_name, "current_user": current_user}
    )


@router.api_route("/evaluar/s/{token}/asignacion/{position}", methods=["GET", "POST"], response_class=HTMLResponse)
def legacy_assignment(token: str, position: str, request: Request):
    # Do not resolve the session: even lazy expiration would violate zero-write rejection.
    return public_unavailable(
        request, "Este formulario cambió. Recarga la evaluación antes de continuar.",
        status.HTTP_409_CONFLICT, reload_url=f"/evaluar/s/{token}",
    )


@router.get("/evaluar/s/{token}", response_class=HTMLResponse)
def public_session(token: str, request: Request, db: Session = Depends(get_db)):
    session = lookup_session(db, token)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    if session.status == SESSION_PREPARED:
        return templates.TemplateResponse(
            "evaluation_public_prepared.html",
            {"request": request, "app_name": settings.app_name, "session": session, "token": token, "public_csrf_token": create_public_evaluation_csrf_token(token),
             "declared_access": os.environ.get('EDC_COMMON_ENABLED')=='1' and db.scalar(select(ParticipationAttempt.id).where(ParticipationAttempt.session_id==session.id)) is not None},
        )
    if session.status == SESSION_IN_PROGRESS:
        return RedirectResponse(next_destination(db,session,token), status_code=status.HTTP_303_SEE_OTHER)
    if session.status == SESSION_COMPLETED:
        return public_unavailable(request, "Esta evaluación ya fue completada.")
    return public_unavailable(request, "Esta sesión ya no está disponible.")


@router.post("/evaluar/s/{token}/iniciar")
def public_session_start(token: str, request: Request, form=Depends(public_form), db: Session = Depends(get_db)):
    if not valid_public_csrf(token, str(form.get("csrf_token", ""))):
        return public_csrf_error(request)
    session = lookup_session(db, token, for_start=True)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    try:
        start_public_session(db, session)
        destination = next_destination(db,session,token)
        db.commit()
    except EvaluationError as error:
        settle_error(db, session)
        return public_unavailable(request, error.errors[0])
    except IntegrityError:
        db.rollback()
        return public_unavailable(request, "No se pudo iniciar la sesión. Recarga la evaluación.", status.HTTP_409_CONFLICT, f"/evaluar/s/{token}")
    return RedirectResponse(destination, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/evaluar/s/{token}/respuestas/{response_id}", response_class=HTMLResponse)
def public_assignment(token: str, response_id: int, request: Request, db: Session = Depends(get_db)):
    session = lookup_session(db, token)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    if session.status != SESSION_IN_PROGRESS:
        return public_unavailable(request, "Esta sesión ya no está disponible.")
    try:
        return render_assignment(request, db, session, token, response_id)
    except CaptureConflict as error:
        return public_unavailable(request, error.errors[0], status.HTTP_409_CONFLICT)


@router.post("/evaluar/s/{token}/respuestas/{response_id}")
def public_assignment_save(token: str, response_id: int, request: Request, form=Depends(public_form), db: Session = Depends(get_db)):
    if not valid_public_csrf(token, str(form.get("csrf_token", ""))):
        return public_csrf_error(request)
    session = lookup_session(db, token)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    if session.status != SESSION_IN_PROGRESS:
        return public_unavailable(request, "Esta sesión ya no está disponible.")
    response = lock_response(db, session, response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Respuesta no disponible para esta sesión.")
    answers = {question.id: str(form.get(f"answer_{question.id}", "")) for question in questions_for_response(db, response)}
    try:
        save_response_answers(db, session, response, answers, expected_state=str(form.get("state_token", "")),
            subject_comment=str(form['subject_comment']) if 'subject_comment' in form else None)
        destination = next_destination(db,session,token)
        db.commit()
    except CaptureConflict as error:
        db.rollback()
        return public_unavailable(request, error.errors[0], status.HTTP_409_CONFLICT, f"/evaluar/s/{token}")
    except AnswerValidationError as error:
        # Validation precedes all mutations. Keep the locks until rendering finishes;
        # the dependency closes this read-only transaction without committing.
        return render_assignment(request, db, session, token, response_id, error.errors, answers,
            str(form['subject_comment']) if 'subject_comment' in form else None)
    except EvaluationError as error:
        settle_error(db, session)
        restored = lookup_session(db, token)
        if restored is None or restored.status != SESSION_IN_PROGRESS:
            return public_unavailable(request, "Esta sesión ya no está disponible.")
        return render_assignment(request, db, restored, token, response_id, error.errors)
    except IntegrityError:
        db.rollback()
        return public_unavailable(request, "No se pudo guardar. Recarga la evaluación.", status.HTTP_409_CONFLICT, f"/evaluar/s/{token}")
    return RedirectResponse(destination, status_code=status.HTTP_303_SEE_OTHER)


def render_coordinator(request,db,session,token,response_id,errors=None,submitted=None):
    response=coordinator_response(db,session)
    if response is None or response.id!=response_id:
        raise HTTPException(404,"Bloque no disponible para esta sesión.")
    questions=coordinator_questions(db,response.instrument_version_id)
    options=valid_options(db,questions)
    values={a.question_id:str(a.scale_option_id) for a in coordinator_answers(db,response)}
    if submitted is not None:
        values={q.id:submitted[q.id] for q in questions if submitted.get(q.id) in {str(o.id) for o in options[q.id]}}
    return templates.TemplateResponse("evaluation_public_coordinator.html",{
        "request":request,"app_name":settings.app_name,"session":session,"token":token,
        "response":response,"coordinator":db.get(Coordinator,response.coordinator_id),
        "questions":questions,"options":options,"values":values,"errors":errors or [],
        "state_token":coordinator_state(db,response),"public_csrf_token":create_public_evaluation_csrf_token(token)},
        status_code=400 if errors else 200)


@router.get("/evaluar/s/{token}/coordinacion/{response_id}",response_class=HTMLResponse)
def public_coordinator(token:str,response_id:int,request:Request,db:Session=Depends(get_db)):
    session=lookup_session(db,token)
    if session is None or session.status!=SESSION_IN_PROGRESS:
        return public_unavailable(request,"Esta sesión no está disponible.")
    return render_coordinator(request,db,session,token,response_id)


@router.post("/evaluar/s/{token}/coordinacion/{response_id}")
def public_coordinator_save(token:str,response_id:int,request:Request,form=Depends(public_form),db:Session=Depends(get_db)):
    if not valid_public_csrf(token,str(form.get("csrf_token",""))): return public_csrf_error(request)
    session=lookup_session(db,token)
    if session is None or session.status!=SESSION_IN_PROGRESS:
        return public_unavailable(request,"Esta sesión no está disponible.")
    response=coordinator_response(db,session)
    if response is None or response.id!=response_id: raise HTTPException(404)
    submitted={q.id:str(form.get(f"answer_{q.id}","")) for q in coordinator_questions(db,response.instrument_version_id)}
    try:
        save_coordinator(db,session,response_id,submitted,str(form.get("state_token","")))
        destination=next_destination(db,session,token);db.commit()
    except CaptureConflict as error:
        db.rollback()
        return public_unavailable(request,error.errors[0],409,f"/evaluar/s/{token}")
    except AnswerValidationError as error:
        return render_coordinator(request,db,session,token,response_id,error.errors,submitted)
    except EvaluationError as error:
        settle_error(db,session)
        return public_unavailable(request,error.errors[0])
    except IntegrityError:
        db.rollback()
        return public_unavailable(request,"No se pudo guardar. Recarga la evaluación.",409,f"/evaluar/s/{token}")
    return RedirectResponse(destination,status_code=303)


def render_summary(request,db,session,token,*,errors=None,comment_value=None):
    responses=session_responses(db,session)
    coordinator=coordinator_response(db,session)
    extra=db.get(SessionExtension,session.id)
    return templates.TemplateResponse("evaluation_public_summary.html",{
        "request":request,"app_name":settings.app_name,"session":session,"token":token,
        "public_csrf_token":create_public_evaluation_csrf_token(token),"responses":responses,
        "complete_count":sum(response_is_complete(db,r) for r in responses),
        "coordinator_response":coordinator,"coordinator_complete":coordinator_complete(db,coordinator),
        "comment_enabled":bool(extra and extra.comment_enabled),
        "comment_value":comment_value if comment_value is not None else (extra.comment or "" if extra else ""),
        "final_state":extension_state(db,session) or "","errors":errors or [],
        "assignment_view":subject_comments.assignment_view},status_code=400 if errors else 200)


@router.get("/evaluar/s/{token}/resumen", response_class=HTMLResponse)
def public_summary(token: str, request: Request, db: Session = Depends(get_db)):
    session = lookup_session(db, token)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    if session.status != SESSION_IN_PROGRESS:
        return public_unavailable(request, "Esta sesión ya no está disponible.")
    return render_summary(request,db,session,token)


@router.post("/evaluar/s/{token}/finalizar")
def public_session_complete(token: str, request: Request, form=Depends(public_form), db: Session = Depends(get_db)):
    if not valid_public_csrf(token, str(form.get("csrf_token", ""))):
        return public_csrf_error(request)
    session = lookup_session(db, token)
    if session is None:
        return public_unavailable(request, "La sesión no está disponible.", status.HTTP_404_NOT_FOUND)
    try:
        complete_public_session(db, session, comment=str(form.get("comment","")),expected_state=str(form.get("final_state","")))
        db.commit()
    except CaptureConflict as error:
        db.rollback()
        return public_unavailable(request,error.errors[0],409,f"/evaluar/s/{token}")
    except AnswerValidationError as error:
        return render_summary(request,db,session,token,errors=error.errors,comment_value=str(form.get("comment",""))[:4000])
    except EvaluationError as error:
        settle_error(db, session)
        return public_unavailable(request, error.errors[0])
    return templates.TemplateResponse("evaluation_public_completed.html", {"request": request, "app_name": settings.app_name})
