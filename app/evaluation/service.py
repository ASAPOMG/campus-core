import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.admin.models import (
    AcademicAssignment,
    AcademicPeriod,
    EvaluationCampaign,
    EvaluationAnswer,
    EvaluationDimension,
    EvaluationInstrumentVersion,
    EvaluationQuestion,
    EvaluationResponse,
    EvaluationScale,
    EvaluationScaleOption,
    EvaluationSession,
    Group,
    PeriodGroup,
    StudyPlan,
    StudyPlanSubject,
)
from app.core.config import settings
from app.core.academic_locks import academic_gate


CAMPAIGN_DRAFT = "DRAFT"
CAMPAIGN_OPEN = "OPEN"
CAMPAIGN_CLOSED = "CLOSED"
SESSION_PREPARED = "PREPARED"
SESSION_IN_PROGRESS = "IN_PROGRESS"
SESSION_COMPLETED = "COMPLETED"
SESSION_EXPIRED = "EXPIRED"
SESSION_CANCELLED = "CANCELLED"


class EvaluationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors


class CaptureConflict(EvaluationError):
    pass


class AnswerValidationError(EvaluationError):
    """Only answer-field errors may redisplay submitted values without saving."""


def lock_campaign(db: Session, campaign_id: int) -> EvaluationCampaign | None:
    campaign = db.scalar(
        select(EvaluationCampaign).where(EvaluationCampaign.id == campaign_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if campaign is not None:
        db.expire(campaign, ["period", "instrument_version"])
    return campaign


def lock_session(db: Session, session_id: int) -> EvaluationSession:
    session = db.scalar(
        select(EvaluationSession).where(EvaluationSession.id == session_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if session is None:
        raise EvaluationError(["La sesión no está disponible."])
    db.expire(session, ["campaign", "period_group", "responses"])
    return session


def lock_response(db: Session, session: EvaluationSession, response_id: int) -> EvaluationResponse | None:
    """Caller holds the session lock; acquire the child locks in a fixed order."""
    response = db.scalar(
        select(EvaluationResponse).where(
            EvaluationResponse.id == response_id,
            EvaluationResponse.evaluation_session_id == session.id,
        ).with_for_update().execution_options(populate_existing=True)
    )
    if response is not None:
        db.scalars(
            select(EvaluationAnswer).where(EvaluationAnswer.evaluation_response_id == response.id)
            .order_by(EvaluationAnswer.id).with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        db.expire(response, ["answers", "academic_assignment", "instrument_version"])
        from app.evaluation.subject_comments import lock_comment
        lock_comment(db, response)
    return response


def response_state_token(response: EvaluationResponse) -> str:
    def timestamp(value):
        return value.isoformat() if value is not None else None

    state = {
        "session": response.evaluation_session_id,
        "response": response.id,
        "assignment": response.academic_assignment_id,
        "group": response.period_group_id,
        "version": response.instrument_version_id,
        "updated": timestamp(response.updated_at),
        "started": timestamp(response.started_at),
        "completed": timestamp(response.completed_at),
        "answers": [
            [answer.id, answer.question_id, answer.scale_option_id, answer.text_value,
             timestamp(answer.updated_at)]
            for answer in sorted(response.answers, key=lambda item: item.id)
        ],
    }
    subject = response.subject_comment
    domain = 'capture-state:v1:'
    if subject is not None:
        domain = 'capture-state:v2:subject-comment:'
        state['subject_comment'] = [subject.context_snapshot, subject.comment, subject.revision]
    payload = domain + json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()


@dataclass
class CampaignFormData:
    period_id: str
    name: str
    starts_at: str
    ends_at: str
    instrument_version_id: str = ""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_datetime(value: str, field_label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as error:
        raise EvaluationError([f"Indica una fecha y hora de {field_label} válidas."]) from error
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def form_data_from_campaign(campaign: EvaluationCampaign) -> CampaignFormData:
    return CampaignFormData(
        period_id=str(campaign.period_id),
        name=campaign.name,
        starts_at=campaign.starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"),
        ends_at=campaign.ends_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"),
        instrument_version_id=str(campaign.instrument_version_id or ""),
    )


def validate_campaign_form(
    db: Session, form_data: CampaignFormData
) -> tuple[AcademicPeriod, str, datetime, datetime, EvaluationInstrumentVersion | None]:
    errors: list[str] = []
    name = " ".join(form_data.name.split())
    period = db.get(AcademicPeriod, int(form_data.period_id)) if form_data.period_id.isdigit() else None
    if period is None:
        errors.append("Selecciona un periodo académico válido.")
    if not name:
        errors.append("El nombre de la convocatoria es obligatorio.")
    try:
        starts_at = parse_datetime(form_data.starts_at, "inicio")
    except EvaluationError as error:
        errors.extend(error.errors)
        starts_at = None
    try:
        ends_at = parse_datetime(form_data.ends_at, "cierre")
    except EvaluationError as error:
        errors.extend(error.errors)
        ends_at = None
    if starts_at and ends_at and starts_at >= ends_at:
        errors.append("La fecha de cierre debe ser posterior a la fecha de inicio.")
    instrument_version = None
    if form_data.instrument_version_id.strip():
        instrument_version = (
            db.get(EvaluationInstrumentVersion, int(form_data.instrument_version_id))
            if form_data.instrument_version_id.isdigit()
            else None
        )
        if instrument_version is None or instrument_version.status != "PUBLISHED":
            errors.append("Selecciona una versión publicada del instrumento o deja la selección pendiente.")
    if errors:
        raise EvaluationError(errors)
    return period, name, starts_at, ends_at, instrument_version


def campaign_is_open(campaign: EvaluationCampaign, at: datetime | None = None) -> bool:
    current_time = at or now_utc()
    return campaign.status == CAMPAIGN_OPEN and campaign.starts_at <= current_time < campaign.ends_at


def campaign_availability_error(campaign: EvaluationCampaign) -> str | None:
    if campaign.status == CAMPAIGN_DRAFT:
        return "La convocatoria está en borrador y todavía no permite sesiones públicas."
    if campaign.status == CAMPAIGN_CLOSED:
        return "La convocatoria está cerrada y ya no permite sesiones nuevas."
    if now_utc() < campaign.starts_at:
        return "La convocatoria aún no alcanza su fecha de inicio."
    if now_utc() >= campaign.ends_at:
        return "La convocatoria alcanzó su fecha de cierre."
    return None


def open_campaign(db: Session, campaign: EvaluationCampaign) -> None:
    if campaign.status == CAMPAIGN_CLOSED:
        raise EvaluationError(["Una convocatoria cerrada no puede volver a abrirse."])
    if campaign.starts_at >= campaign.ends_at:
        raise EvaluationError(["La convocatoria tiene fechas inválidas."])
    if campaign.instrument_version is None:
        raise EvaluationError(["Asocia una versión publicada del instrumento antes de abrir la convocatoria."])
    if campaign.instrument_version.status != "PUBLISHED":
        raise EvaluationError(["La convocatoria sólo puede abrirse con una versión publicada del instrumento."])
    availability_error = campaign_availability_error(campaign)
    if availability_error and "borrador" not in availability_error:
        raise EvaluationError([availability_error])
    campaign.status = CAMPAIGN_OPEN


def close_campaign(campaign: EvaluationCampaign) -> None:
    campaign.status = CAMPAIGN_CLOSED


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_public_token() -> str:
    return secrets.token_urlsafe(32)


def get_campaign_or_404(db: Session, campaign_id: int, *, lock: bool = False) -> EvaluationCampaign | None:
    if lock:
        return lock_campaign(db, campaign_id)
    return db.scalar(
        select(EvaluationCampaign)
        .options(joinedload(EvaluationCampaign.period), joinedload(EvaluationCampaign.instrument_version).joinedload(EvaluationInstrumentVersion.instrument))
        .where(EvaluationCampaign.id == campaign_id)
    )


def ensure_campaign_version_is_changeable(
    db: Session, campaign: EvaluationCampaign, instrument_version_id: int | None
) -> None:
    if campaign.instrument_version_id == instrument_version_id:
        return
    blocking_session_exists = db.scalar(
        select(EvaluationSession.id).where(
            EvaluationSession.campaign_id == campaign.id,
            EvaluationSession.status.in_({SESSION_PREPARED, SESSION_IN_PROGRESS, SESSION_COMPLETED}),
        ).limit(1)
    )
    referenced_response = db.scalar(select(EvaluationResponse.id).join(EvaluationSession, EvaluationResponse.evaluation_session_id == EvaluationSession.id).where(
        EvaluationSession.campaign_id == campaign.id).limit(1))
    if blocking_session_exists is not None or referenced_response is not None:
        raise EvaluationError([
            "No puedes cambiar la versión del instrumento porque esta convocatoria ya tiene sesiones preparadas, en progreso o completadas."
        ])


def ensure_campaign_period_is_changeable(db, campaign, period_id):
    if period_id == campaign.period_id:
        return
    if campaign.status == CAMPAIGN_OPEN or db.scalar(select(EvaluationSession.id).where(
        EvaluationSession.campaign_id == campaign.id).limit(1)) is not None:
        raise EvaluationError(["No puedes cambiar el periodo de una convocatoria abierta o con sesiones existentes."])


def update_campaign_context(db, campaign_id, form_data):
    academic_gate(db)
    campaign = lock_campaign(db, campaign_id)
    if campaign is None:
        raise EvaluationError(["Convocatoria no encontrada."])
    period, name, start, end, version = validate_campaign_form(db, form_data)
    ensure_campaign_period_is_changeable(db, campaign, period.id)
    ensure_campaign_version_is_changeable(db, campaign, version.id if version else None)
    campaign.period_id, campaign.name, campaign.starts_at, campaign.ends_at = period.id, name, start, end
    campaign.instrument_version_id = version.id if version else None
    return campaign


def get_period_group_or_404(db: Session, period_group_id: int) -> PeriodGroup | None:
    return db.scalar(
        select(PeriodGroup)
        .options(joinedload(PeriodGroup.period), joinedload(PeriodGroup.group).joinedload(Group.career))
        .where(PeriodGroup.id == period_group_id)
    )


def evaluable_assignments(db: Session, period_group: PeriodGroup) -> list[AcademicAssignment]:
    assignments = db.scalars(
        select(AcademicAssignment)
        .options(joinedload(AcademicAssignment.subject), joinedload(AcademicAssignment.teacher))
        .where(
            AcademicAssignment.period_group_id == period_group.id,
            AcademicAssignment.is_active.is_(True),
            AcademicAssignment.teacher_id.is_not(None),
        )
    ).all()
    plan = db.scalar(
        select(StudyPlan)
        .options(selectinload(StudyPlan.subjects))
        .where(StudyPlan.career_id == period_group.group.career_id, StudyPlan.is_active.is_(True))
    )
    display_order = {
        item.subject_id: item.display_order
        for item in plan.subjects
        if item.level_number == period_group.group.level_number
    } if plan else {}
    return sorted(
        assignments,
        key=lambda assignment: (
            display_order.get(assignment.subject_id, 1_000_000),
            assignment.subject.name.casefold(),
            assignment.id,
        ),
    )


def prepare_evaluation_session(
    db: Session, campaign: EvaluationCampaign, period_group: PeriodGroup
) -> tuple[EvaluationSession, str, int, int]:
    academic_gate(db, shared=True)
    db.refresh(period_group)
    db.expire(period_group, ["period", "group"])
    campaign = lock_campaign(db, campaign.id)
    if campaign is None:
        raise EvaluationError(["La convocatoria no está disponible."])
    availability_error = campaign_availability_error(campaign)
    if availability_error:
        raise EvaluationError([availability_error])
    if campaign.period_id != period_group.period_id:
        raise EvaluationError(["El grupo por periodo no pertenece al periodo de la convocatoria."])
    if not period_group.is_active or not period_group.group.is_active:
        raise EvaluationError(["Sólo puedes preparar sesiones para grupos por periodo activos."])
    active_assignments = db.scalars(
        select(AcademicAssignment).where(
            AcademicAssignment.period_group_id == period_group.id,
            AcademicAssignment.is_active.is_(True),
        )
    ).all()
    evaluable = [assignment for assignment in active_assignments if assignment.teacher_id is not None]
    if not active_assignments:
        raise EvaluationError(["El grupo no tiene carga académica activa para evaluar."])
    if not evaluable:
        raise EvaluationError(["El grupo no tiene asignaciones con docente disponibles para evaluar."])
    token = generate_public_token()
    session = EvaluationSession(
        campaign_id=campaign.id,
        period_group_id=period_group.id,
        token_hash=token_hash(token),
        status=SESSION_PREPARED,
        expires_at=now_utc() + timedelta(minutes=settings.evaluation_session_prepare_minutes),
    )
    db.add(session)
    db.flush()
    from app.evaluation.subject_comments import freeze_prepared
    freeze_prepared(db, session)
    return session, token, len(evaluable), len(active_assignments) - len(evaluable)


def expire_if_needed(db: Session, session: EvaluationSession) -> bool:
    session = lock_session(db, session.id)
    if session.status in {SESSION_PREPARED, SESSION_IN_PROGRESS} and now_utc() >= session.expires_at:
        session.status = SESSION_EXPIRED
        return True
    return session.status == SESSION_EXPIRED


def get_public_session(db: Session, token: str, *, for_start: bool = False) -> EvaluationSession | None:
    if for_start:
        academic_gate(db, shared=True)
    candidate_hash = token_hash(token)
    identity = db.execute(
        select(EvaluationSession.id, EvaluationSession.campaign_id)
        .where(EvaluationSession.token_hash == candidate_hash)
    ).first()
    if identity is None:
        return None
    if for_start:
        lock_campaign(db, identity.campaign_id)
    session = lock_session(db, identity.id)
    if not hmac.compare_digest(session.token_hash, candidate_hash):
        return None
    if session.campaign_id != identity.campaign_id:
        raise EvaluationError(["El contexto de la sesión cambió. Recarga la evaluación."])
    expire_if_needed(db, session)
    return session


def start_public_session(db: Session, session: EvaluationSession) -> None:
    academic_gate(db, shared=True)
    lock_campaign(db, session.campaign_id)
    session = lock_session(db, session.id)
    if session.status != SESSION_PREPARED:
        raise EvaluationError(["Esta sesión ya no está disponible para iniciar."])
    if expire_if_needed(db, session):
        raise EvaluationError(["Esta sesión expiró antes de iniciarse."])
    instrument_version = session.campaign.instrument_version
    if instrument_version is None or instrument_version.status != "PUBLISHED":
        raise EvaluationError(["Esta sesión no tiene un instrumento publicado disponible para capturar respuestas."])
    from app.evaluation.institutional import proposal_publication_gate
    proposal_publication_gate(db, instrument_version)
    availability_error = campaign_availability_error(session.campaign)
    if availability_error:
        raise EvaluationError([availability_error])
    assignments = evaluable_assignments(db, session.period_group)
    if not assignments:
        raise EvaluationError(["No hay asignaciones evaluables disponibles para iniciar esta sesión."])
    from app.evaluation.institutional import freeze_extension
    freeze_extension(db, session)
    existing_response_ids = set(db.scalars(
        select(EvaluationResponse.academic_assignment_id).where(
            EvaluationResponse.evaluation_session_id == session.id
        )
    ).all())
    for assignment in assignments:
        if assignment.id not in existing_response_ids:
            db.add(EvaluationResponse(
                evaluation_session_id=session.id,
                academic_assignment_id=assignment.id,
                period_group_id=session.period_group_id,
                instrument_version_id=instrument_version.id,
            ))
    db.flush()
    session.status = SESSION_IN_PROGRESS
    session.started_at = now_utc()
    session.expires_at = now_utc() + timedelta(minutes=settings.evaluation_session_completion_minutes)
    from app.evaluation.subject_comments import freeze_blocks
    freeze_blocks(db, session, session_responses(db, session))


def complete_public_session(db: Session, session: EvaluationSession, *, comment=None, expected_state=None) -> None:
    session = lock_session(db, session.id)
    if session.status != SESSION_IN_PROGRESS:
        raise EvaluationError(["Esta sesión ya no está disponible para finalizar."])
    if expire_if_needed(db, session):
        raise EvaluationError(["Esta sesión expiró antes de finalizar."])
    response_ids = db.scalars(
        select(EvaluationResponse.id).where(EvaluationResponse.evaluation_session_id == session.id)
        .order_by(EvaluationResponse.id).with_for_update()
    ).all()
    responses = [lock_response(db, session, response_id) for response_id in response_ids]
    if not responses or any(not response_is_complete(db, response) for response in responses):
        raise EvaluationError(["Completa todas las asignaciones requeridas antes de finalizar la evaluación."])
    from app.evaluation.institutional import finalize_extension
    finalize_extension(db, session, comment=comment, expected_state=expected_state)
    session.status = SESSION_COMPLETED
    session.completed_at = now_utc()


def cancel_session(db: Session, session: EvaluationSession) -> None:
    session = lock_session(db, session.id)
    if session.status not in {SESSION_PREPARED, SESSION_IN_PROGRESS}:
        raise EvaluationError(["Sólo pueden cancelarse sesiones preparadas o en progreso."])
    session.status = SESSION_CANCELLED


def session_responses(db: Session, session: EvaluationSession) -> list[EvaluationResponse]:
    """Return the fixed scope captured at start, in academic rather than teacher order."""
    responses = db.scalars(
        select(EvaluationResponse)
        .options(
            joinedload(EvaluationResponse.academic_assignment).joinedload(AcademicAssignment.subject),
            joinedload(EvaluationResponse.academic_assignment).joinedload(AcademicAssignment.teacher),
            selectinload(EvaluationResponse.answers).joinedload(EvaluationAnswer.scale_option),
        )
        .where(EvaluationResponse.evaluation_session_id == session.id)
    ).all()
    plan = db.scalar(
        select(StudyPlan)
        .options(selectinload(StudyPlan.subjects))
        .where(
            StudyPlan.career_id == session.period_group.group.career_id,
            StudyPlan.is_active.is_(True),
        )
    )
    display_order = {
        item.subject_id: item.display_order
        for item in plan.subjects
        if item.level_number == session.period_group.group.level_number
    } if plan else {}
    return sorted(
        responses,
        key=lambda response: (
            display_order.get(response.academic_assignment.subject_id, 1_000_000),
            response.academic_assignment.subject.name.casefold(),
            response.academic_assignment.id,
        ),
    )


def questions_for_response(db: Session, response: EvaluationResponse) -> list[EvaluationQuestion]:
    questions = db.scalars(
        select(EvaluationQuestion)
        .options(joinedload(EvaluationQuestion.instrument_version))
        .where(
            EvaluationQuestion.instrument_version_id == response.instrument_version_id,
            EvaluationQuestion.is_active.is_(True),
        )
    ).all()
    dimension_orders = {
        item.id: item.display_order
        for item in db.scalars(
            select(EvaluationDimension).where(
                EvaluationDimension.instrument_version_id == response.instrument_version_id
            )
        ).all()
    }
    return sorted(
        questions,
        key=lambda question: (
            dimension_orders.get(question.dimension_id, 1_000_000),
            question.display_order,
            question.id,
        ),
    )


def _valid_answer_for_question(
    db: Session, answer: EvaluationAnswer | None, question: EvaluationQuestion
) -> bool:
    if answer is None:
        return False
    if question.question_type == "SCALE":
        if answer.scale_option_id is None or answer.text_value is not None:
            return False
        option = db.get(EvaluationScaleOption, answer.scale_option_id)
        return option is not None and option.scale_id == question.scale_id and option.is_active
    if question.question_type == "OPEN_TEXT":
        return answer.scale_option_id is None and bool((answer.text_value or "").strip())
    return False


def response_is_complete(db: Session, response: EvaluationResponse) -> bool:
    from app.evaluation.instrument_contracts import validate_instrument_contract
    validate_instrument_contract(db, response.instrument_version)
    answers = {answer.question_id: answer for answer in response.answers}
    return all(
        _valid_answer_for_question(db, answers.get(question.id), question)
        for question in questions_for_response(db, response)
        if question.is_required
    )


def save_response_answers(
    db: Session,
    session: EvaluationSession,
    response: EvaluationResponse,
    submitted_answers: dict[int, str],
    *,
    expected_state: str,
    subject_comment: str | None = None,
) -> None:
    """Validate the complete block before mutating it, then update it atomically."""
    session = lock_session(db, session.id)
    response = lock_response(db, session, response.id)
    if response is None:
        raise EvaluationError(["La asignación no pertenece a esta sesión."])
    if session.status != SESSION_IN_PROGRESS:
        raise EvaluationError(["Esta sesión ya no permite guardar respuestas."])
    if expire_if_needed(db, session):
        raise EvaluationError(["La sesión expiró y ya no permite guardar respuestas."])
    if response.evaluation_session_id != session.id:
        raise EvaluationError(["La asignación no pertenece a esta sesión."])
    version = session.campaign.instrument_version
    if version is None or version.status != "PUBLISHED" or response.instrument_version_id != version.id:
        raise EvaluationError(["La sesión no tiene una versión publicada válida para guardar respuestas."])
    if response.period_group_id != session.period_group_id or response.academic_assignment.period_group_id != session.period_group_id:
        raise EvaluationError(["La asignación no pertenece al grupo por periodo de esta sesión."])
    from app.evaluation.subject_comments import validate_context, normalized_comment
    subject_row = validate_context(db, session, response)
    if (
        len(expected_state) != 64
        or any(char not in "0123456789abcdef" for char in expected_state)
        or not hmac.compare_digest(response_state_token(response), expected_state)
    ):
        raise CaptureConflict(["Este formulario está desactualizado. Recarga la evaluación antes de guardar."])
    from app.evaluation.instrument_contracts import validate_instrument_contract
    validate_instrument_contract(db, version)
    questions = questions_for_response(db, response)
    if not questions:
        raise EvaluationError(["El instrumento no tiene preguntas activas disponibles."])
    valid_question_ids = {question.id for question in questions}
    if any(question_id not in valid_question_ids for question_id in submitted_answers):
        raise EvaluationError(["La solicitud contiene preguntas que no pertenecen al instrumento de esta sesión."])

    normalized: dict[int, tuple[int | None, str | None]] = {}
    errors: list[str] = []
    for question in questions:
        submitted = submitted_answers.get(question.id, "").strip()
        if question.question_type == "SCALE":
            option = db.get(EvaluationScaleOption, int(submitted)) if submitted.isdigit() else None
            if not submitted:
                if question.is_required:
                    errors.append(f"Responde la pregunta {question.display_order}.")
                continue
            if option is None or option.scale_id != question.scale_id or not option.is_active:
                errors.append(f"La opción elegida para la pregunta {question.display_order} no es válida.")
                continue
            normalized[question.id] = (option.id, None)
        elif question.question_type == "OPEN_TEXT":
            if not submitted:
                if question.is_required:
                    errors.append(f"Responde la pregunta {question.display_order}.")
                continue
            if len(submitted) > 2000:
                errors.append(f"La respuesta de la pregunta {question.display_order} supera el límite de 2000 caracteres.")
                continue
            normalized[question.id] = (None, submitted)
        else:
            errors.append(f"La pregunta {question.display_order} tiene una configuración no válida.")
    try:
        normalized_subject = normalized_comment(subject_row, subject_comment)
    except AnswerValidationError as error:
        errors.extend(error.errors)
    if errors:
        raise AnswerValidationError(errors)

    existing_answers = {answer.question_id: answer for answer in response.answers}
    for question in questions:
        answer_value = normalized.get(question.id)
        existing = existing_answers.get(question.id)
        if answer_value is None:
            if existing is not None and not question.is_required:
                db.delete(existing)
            continue
        option_id, text_value = answer_value
        answer = existing or EvaluationAnswer(evaluation_response_id=response.id, question_id=question.id)
        answer.scale_option_id = option_id
        answer.text_value = text_value
        db.add(answer)
    if response.started_at is None:
        response.started_at = now_utc()
    if subject_row is not None:
        subject_row.comment = normalized_subject
        subject_row.revision += 1
    db.flush()
    db.refresh(response, attribute_names=["answers"])
    response.completed_at = now_utc() if response_is_complete(db, response) else None
    db.flush()


def first_incomplete_response_id(db: Session, session: EvaluationSession) -> int | None:
    responses = session_responses(db, session)
    for response in responses:
        if not response_is_complete(db, response):
            return response.id
    return None
