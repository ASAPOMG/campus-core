"""Opt-in capture under the existing parent-session lock; callers own transactions."""
import hashlib
import hmac
import json
from fractions import Fraction
from statistics import mean
from sqlalchemy import select
from app.admin.models import EvaluationInstrumentVersion, EvaluationQuestion, EvaluationScaleOption, EvaluationSession
from app.core.config import settings
from app.evaluation.institutional_models import (
    CampaignExtension, Coordinator, CoordinatorAnswer, CoordinatorCoverage,
    CoordinatorResponse, InstrumentProposal, SessionExtension,
)
from app.evaluation.service import (
    AnswerValidationError, CaptureConflict, EvaluationError, expire_if_needed,
    lock_session, now_utc, response_state_token, session_responses,
)

SCALE = (("SIEMPRE",10),("CASI SIEMPRE",8),("A VECES",6),("CASI NUNCA",4),("NUNCA",2))


def signature(domain, value):
    payload=json.dumps([domain,value],sort_keys=True,separators=(",",":"),default=str)
    return hmac.new(settings.secret_key.encode(),payload.encode(),hashlib.sha256).hexdigest()


def proposal_publication_gate(db, version):
    proposal=db.get(InstrumentProposal,version.id)
    if proposal and (not proposal.ratified or proposal.required_decision is None):
        raise EvaluationError(["La propuesta de Dirección requiere ratificación y decisión de obligatoriedad antes de publicarse."])


def freeze_extension(db, session):
    """Called once during start, never preparation; all mutations share its transaction."""
    config=db.get(CampaignExtension,session.campaign_id)
    if config is None:
        return
    if db.get(SessionExtension,session.id) is not None:
        raise EvaluationError(["La sesión ya tiene un alcance institucional fijado."])
    if config.coordinator_version_id is not None:
        version=db.get(EvaluationInstrumentVersion,config.coordinator_version_id)
        if version is None or version.status!="PUBLISHED":
            raise EvaluationError(["El instrumento de coordinación no está publicado."])
        if version.instrument_id==session.campaign.instrument_version.instrument_id:
            raise EvaluationError(["Coordinadores y docentes requieren instrumentos separados."])
        proposal_publication_gate(db,version)
        questions=coordinator_questions(db,version.id)
        if len(questions)!=2 or any(q.question_type!="SCALE" for q in questions):
            raise EvaluationError(["El instrumento de coordinación requiere dos preguntas de escala."])
        from app.evaluation.coordinator_service import selected_coverage
        selected=selected_coverage(db,session,config.coordinator_scope)
        db.add(CoordinatorResponse(session_id=session.id,coverage_id=selected.id,
            coordinator_id=selected.coordinator_id,instrument_version_id=version.id))
    db.add(SessionExtension(session_id=session.id,comment_enabled=config.comment_enabled))
    db.flush()


def coordinator_questions(db, version_id):
    return db.scalars(select(EvaluationQuestion).where(
        EvaluationQuestion.instrument_version_id==version_id,EvaluationQuestion.is_active.is_(True))
        .order_by(EvaluationQuestion.display_order,EvaluationQuestion.id)).all()


def coordinator_response(db, session):
    return db.scalar(select(CoordinatorResponse).where(CoordinatorResponse.session_id==session.id)
        .with_for_update().execution_options(populate_existing=True))


def coordinator_answers(db, response):
    return db.scalars(select(CoordinatorAnswer).where(CoordinatorAnswer.response_id==response.id)
        .order_by(CoordinatorAnswer.id).with_for_update().execution_options(populate_existing=True)).all()


def coordinator_state(db, response):
    return signature("edc:coordinator-state:v1",[response.id,response.session_id,response.coordinator_id,
        response.coverage_id,response.instrument_version_id,response.started_at,response.completed_at,
        [[a.id,a.question_id,a.scale_option_id,a.updated_at] for a in coordinator_answers(db,response)]])


def verify_state(expected, actual):
    if (not isinstance(expected,str) or len(expected)!=64 or not expected.isascii()
        or not hmac.compare_digest(expected,actual)):
        raise CaptureConflict(["Este formulario está desactualizado. Recarga la evaluación antes de guardar."])


def valid_options(db, questions):
    scale_ids={q.scale_id for q in questions}
    rows=db.scalars(select(EvaluationScaleOption).where(
        EvaluationScaleOption.scale_id.in_(scale_ids),EvaluationScaleOption.is_active.is_(True))
        .order_by(EvaluationScaleOption.display_order,EvaluationScaleOption.id)).all()
    return {q.id:[o for o in rows if o.scale_id==q.scale_id] for q in questions}


def coordinator_complete(db, response):
    if response is None:
        return True
    questions=coordinator_questions(db,response.instrument_version_id)
    options=valid_options(db,questions)
    answers={a.question_id:a.scale_option_id for a in coordinator_answers(db,response)}
    return bool(questions) and all(answers.get(q.id) in {o.id for o in options[q.id]}
        for q in questions if q.is_required)


def save_coordinator(db, session, response_id, submitted, expected_state):
    session=lock_session(db,session.id)
    if session.status!="IN_PROGRESS" or expire_if_needed(db,session):
        raise EvaluationError(["Esta sesión ya no permite guardar respuestas."])
    response=coordinator_response(db,session)
    if response is None or response.id!=response_id:
        raise EvaluationError(["El bloque de coordinación no pertenece a esta sesión."])
    verify_state(expected_state,coordinator_state(db,response))
    version=db.get(EvaluationInstrumentVersion,response.instrument_version_id)
    if version.status!="PUBLISHED":
        raise EvaluationError(["El instrumento de coordinación no está disponible."])
    questions=coordinator_questions(db,response.instrument_version_id)
    options=valid_options(db,questions)
    if set(submitted)-{q.id for q in questions}:
        raise EvaluationError(["Hay preguntas ajenas al instrumento de coordinación."])
    normalized={};errors=[]
    for q in questions:
        value=submitted.get(q.id,"").strip()
        allowed={str(o.id):o.id for o in options[q.id]}
        if not value:
            if q.is_required: errors.append(f"Responde la pregunta {q.display_order} de coordinación.")
        elif value not in allowed:
            errors.append(f"La opción de la pregunta {q.display_order} de coordinación no es válida.")
        else:
            normalized[q.id]=allowed[value]
    if errors:
        raise AnswerValidationError(errors)
    existing={a.question_id:a for a in coordinator_answers(db,response)}
    for q in questions:
        if q.id not in normalized:
            if q.id in existing: db.delete(existing[q.id])
            continue
        answer=existing.get(q.id) or CoordinatorAnswer(response_id=response.id,question_id=q.id)
        answer.scale_option_id=normalized[q.id];db.add(answer)
    response.started_at=response.started_at or now_utc()
    response.completed_at=now_utc()
    db.flush()


def extension_state(db, session):
    from app.evaluation.subject_comments import session_contract
    subject = session_contract(db, session)
    extra=db.scalar(select(SessionExtension).where(SessionExtension.session_id==session.id)
        .with_for_update().execution_options(populate_existing=True))
    if extra is None and subject is None:
        return None
    response=coordinator_response(db,session)
    return signature("edc:final-state:v2:subject-comment" if subject else "edc:final-state:v1",[session.id,session.status,session.expires_at,
        extra.comment_enabled if extra else False,extra.comment if extra else None,
        [response_state_token(r) for r in sorted(session_responses(db,session),key=lambda r:r.id)],
        coordinator_state(db,response) if response else None])


def finalize_extension(db, session, *, comment=None, expected_state=None):
    from app.evaluation.subject_comments import session_contract
    subject = session_contract(db, session)
    extra=db.scalar(select(SessionExtension).where(SessionExtension.session_id==session.id)
        .with_for_update().execution_options(populate_existing=True))
    if extra is None:
        if subject:
            verify_state(expected_state, extension_state(db, session))
        if comment not in (None,""):
            raise EvaluationError(["Esta sesión no admite comentario general."])
        return
    verify_state(expected_state,extension_state(db,session))
    response=coordinator_response(db,session)
    if not coordinator_complete(db,response):
        raise EvaluationError(["Completa el bloque de coordinación antes de finalizar."])
    if comment and not extra.comment_enabled:
        raise EvaluationError(["Esta sesión no admite comentario general."])
    if comment is not None and len(comment)>500:
        raise AnswerValidationError(["El comentario general supera el máximo de 500 caracteres."])
    # All validation precedes this mutation; the parent session is still locked.
    if extra.comment_enabled:
        extra.comment=comment.strip() or None if comment is not None else None


def coordinator_results(db, campaign_id, version_id):
    """Aggregates only; exposed exclusively by the CC-approved coordination grant."""
    rows=db.execute(select(CoordinatorResponse.coordinator_id,CoordinatorResponse.id,
        CoordinatorAnswer.question_id,EvaluationScaleOption.numeric_value,EvaluationQuestion.scale_id)
        .join(EvaluationSession,EvaluationSession.id==CoordinatorResponse.session_id)
        .join(CoordinatorAnswer,CoordinatorAnswer.response_id==CoordinatorResponse.id)
        .join(EvaluationQuestion,EvaluationQuestion.id==CoordinatorAnswer.question_id)
        .join(EvaluationScaleOption,EvaluationScaleOption.id==CoordinatorAnswer.scale_option_id)
        .where(EvaluationSession.campaign_id==campaign_id,EvaluationSession.status=="COMPLETED",
            CoordinatorResponse.completed_at.is_not(None),CoordinatorResponse.instrument_version_id==version_id,
            EvaluationQuestion.instrument_version_id==version_id,EvaluationQuestion.is_active.is_(True),
            EvaluationScaleOption.scale_id==EvaluationQuestion.scale_id,
            EvaluationScaleOption.is_active.is_(True),EvaluationScaleOption.numeric_value.is_not(None))).all()
    grouped={}
    for coordinator,block,question,value,scale in rows:
        grouped.setdefault((coordinator,scale),{}).setdefault(question,[]).append((block,value))
    return [{"coordinator_id":coordinator,"scale_id":scale,"version_id":version_id,
        "campaign_id":campaign_id,"score":mean(mean(Fraction(v) for _,v in values) for values in questions.values()),
        "question_count":len(questions),"response_count":len({block for values in questions.values() for block,_ in values})}
        for (coordinator,scale),questions in sorted(grouped.items())]
