"""Coordination mutations share the academic gate; callers own commit/rollback."""
from sqlalchemy import select

from app.admin.models import EvaluationInstrumentVersion, EvaluationSession, Group, PeriodGroup
from app.auth.models import User
from app.core.academic_locks import academic_service
from app.core.permissions import grants_for, require_grants
from app.evaluation.institutional_models import CampaignExtension, Coordinator, CoordinatorCoverage, CoordinatorCoverageAudit
from app.evaluation.service import EvaluationError, lock_campaign

SCOPES = {"LEGACY_CAREER", "GROUP"}


def operator_for(db, operator):
    fresh = db.scalar(select(User).where(User.id == operator.id).execution_options(populate_existing=True)) if operator else None
    require_grants(grants_for(fresh), "evaluacion.coordinacion.administrar")
    return fresh


def valid_reason(reason):
    value = " ".join(reason.split())
    if not value or len(value) > 500:
        raise EvaluationError(["Indica un motivo de entre 1 y 500 caracteres."])
    return value


def active_coordinator(db, coordinator_id):
    person = db.scalar(select(Coordinator).where(Coordinator.id == coordinator_id)
        .with_for_update().execution_options(populate_existing=True))
    if person is None or not person.is_active:
        raise EvaluationError(["Selecciona un coordinador activo."])
    return person


def coverage_state(coverage):
    from app.evaluation.institutional import signature
    return signature("edc:coverage:v1", [coverage.id, coverage.coordinator_id, coverage.scope,
        coverage.career_id, coverage.period_id, coverage.period_group_id, coverage.is_active])


def checked_coverage(db, coverage_id, expected_state):
    from app.evaluation.institutional import verify_state
    coverage = db.scalar(select(CoordinatorCoverage).where(CoordinatorCoverage.id == coverage_id)
        .with_for_update().execution_options(populate_existing=True))
    if coverage is None:
        raise EvaluationError(["Cobertura no encontrada."])
    verify_state(expected_state, coverage_state(coverage))
    if not coverage.is_active:
        raise EvaluationError(["La cobertura ya está inactiva."])
    return coverage


@academic_service
def save_coordinator_identity(db, operator, name, *, coordinator_id=None, is_active=True):
    operator_for(db, operator)
    name = " ".join(name.split())
    if not name or len(name) > 180:
        raise EvaluationError(["Indica un nombre de entre 1 y 180 caracteres."])
    if coordinator_id is None:
        person = Coordinator(full_name=name, is_active=is_active)
        db.add(person)
    else:
        person = db.scalar(select(Coordinator).where(Coordinator.id == coordinator_id).with_for_update())
        if person is None:
            raise EvaluationError(["Coordinador no encontrado."])
        person.full_name, person.is_active = name, is_active
    db.flush()
    return person


@academic_service
def create_group_coverage(db, operator, coordinator_id, period_group_id, reason):
    operator = operator_for(db, operator)
    reason = valid_reason(reason)
    person = active_coordinator(db, coordinator_id)
    group = db.scalar(select(PeriodGroup).join(Group).where(PeriodGroup.id == period_group_id,
        PeriodGroup.is_active.is_(True), Group.is_active.is_(True)))
    if group is None:
        raise EvaluationError(["Selecciona un grupo por periodo activo."])
    if db.scalar(select(CoordinatorCoverage.id).where(CoordinatorCoverage.scope == "GROUP",
        CoordinatorCoverage.period_group_id == group.id, CoordinatorCoverage.is_active.is_(True))) is not None:
        raise EvaluationError(["El grupo ya tiene una cobertura activa; utiliza la sustitución."])
    coverage = CoordinatorCoverage(coordinator_id=person.id, scope="GROUP", period_group_id=group.id,
        career_id=None, period_id=None, is_active=True)
    db.add(coverage); db.flush()
    db.add(CoordinatorCoverageAudit(operator_id=operator.id, new_coverage_id=coverage.id,
        action="CREATE", reason=reason)); db.flush()
    return coverage


@academic_service
def replace_coverage(db, operator, coverage_id, coordinator_id, reason, expected_state):
    operator = operator_for(db, operator)
    reason = valid_reason(reason)
    old = checked_coverage(db, coverage_id, expected_state)
    person = active_coordinator(db, coordinator_id)
    # Deactivate/flush before inserting so the partial unique index never sees two active rows.
    old.is_active = False; db.flush()
    new = CoordinatorCoverage(coordinator_id=person.id, scope=old.scope, career_id=old.career_id,
        period_id=old.period_id, period_group_id=old.period_group_id, is_active=True)
    db.add(new); db.flush()
    db.add(CoordinatorCoverageAudit(operator_id=operator.id, old_coverage_id=old.id,
        new_coverage_id=new.id, action="REPLACE", reason=reason)); db.flush()
    return new


@academic_service
def deactivate_coverage(db, operator, coverage_id, reason, expected_state):
    operator = operator_for(db, operator)
    reason = valid_reason(reason)
    coverage = checked_coverage(db, coverage_id, expected_state)
    coverage.is_active = False
    db.add(CoordinatorCoverageAudit(operator_id=operator.id, old_coverage_id=coverage.id,
        action="DEACTIVATE", reason=reason)); db.flush()


def selected_coverage(db, session, scope):
    if scope not in SCOPES:
        raise EvaluationError(["El contrato de coordinación no es válido."])
    query = select(CoordinatorCoverage).join(Coordinator).where(
        CoordinatorCoverage.scope == scope, CoordinatorCoverage.is_active.is_(True), Coordinator.is_active.is_(True))
    if scope == "GROUP":
        query = query.where(CoordinatorCoverage.period_group_id == session.period_group_id)
    else:
        query = query.where(CoordinatorCoverage.period_id == session.period_group.period_id,
            CoordinatorCoverage.career_id == session.period_group.group.career_id)
    matches = db.scalars(query.order_by(CoordinatorCoverage.id).with_for_update(of=CoordinatorCoverage)
        .execution_options(populate_existing=True)).all()
    if len(matches) != 1:
        raise EvaluationError(["La cobertura de coordinación está ausente o es ambigua. Consulta al responsable."])
    return matches[0]


@academic_service
def configure_campaign_coordination(db, campaign_id, version_id, scope):
    """Authorized by campaign-update routes, not by coordination identity administration."""
    from app.evaluation.institutional import coordinator_questions, proposal_publication_gate
    if scope not in SCOPES:
        raise EvaluationError(["Selecciona un contrato de coordinación válido."])
    campaign = lock_campaign(db, campaign_id)
    if campaign is None:
        raise EvaluationError(["Convocatoria no encontrada."])
    config = db.scalar(select(CampaignExtension).where(CampaignExtension.campaign_id == campaign.id)
        .with_for_update().execution_options(populate_existing=True))
    old = (config.coordinator_version_id, config.coordinator_scope) if config else (None, "LEGACY_CAREER")
    if version_id is None:
        scope = "LEGACY_CAREER"
    if old != (version_id, scope) and db.scalar(select(EvaluationSession.id).where(
        EvaluationSession.campaign_id == campaign.id, EvaluationSession.started_at.is_not(None)).limit(1)) is not None:
        raise EvaluationError(["La coordinación queda bloqueada desde el inicio de la primera sesión."])
    if version_id is not None:
        version = db.get(EvaluationInstrumentVersion, version_id)
        if version is None or version.status != "PUBLISHED":
            raise EvaluationError(["Selecciona una versión publicada de coordinación."])
        proposal_publication_gate(db, version)
        if campaign.instrument_version and version.instrument_id == campaign.instrument_version.instrument_id:
            raise EvaluationError(["Coordinación y docentes requieren instrumentos separados."])
        questions = coordinator_questions(db, version.id)
        if len(questions) != 2 or any(q.question_type != "SCALE" for q in questions):
            raise EvaluationError(["El instrumento de coordinación requiere dos preguntas de escala."])
    if config is None:
        config = CampaignExtension(campaign_id=campaign.id, comment_enabled=False)
        db.add(config)
    config.coordinator_version_id, config.coordinator_scope = version_id, scope
    db.flush()
    return config
