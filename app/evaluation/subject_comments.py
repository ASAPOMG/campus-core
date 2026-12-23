"""Subject-comment snapshots and validation under the existing session lock."""
import hashlib
import os
from types import SimpleNamespace
from sqlalchemy import select
from app.admin.models import EvaluationSession
from app.evaluation.subject_comment_models import SubjectCommentCampaign, SubjectCommentSession, SubjectComment

CONTRACT = 'subject-comment-v1'
NOTICE_VERSION = 'subject-comment-notice-20261108-v1'
NOTICE_TEXT = ('Este comentario es opcional y quedará asociado a la asignatura y al docente que aparecen '
    'en este bloque de evaluación. La persona responsable designada por la institución podrá leerlo de forma '
    'privada para revisar y mejorar la experiencia académica. No se mostrará tu nombre ni matrícula en el '
    'visor, pero el texto que escribas puede permitir reconocer personas o situaciones. Evita incluir nombres, '
    'matrículas, teléfonos u otros datos personales. La opinión no se atribuirá a otro docente ni se tratará '
    'automáticamente como un hecho comprobado. No se autoriza distribuir el comentario a terceros.')
NOTICE_SHA256 = hashlib.sha256(NOTICE_TEXT.encode()).hexdigest()
LABEL = '¿Qué podría mejorar en esta asignatura?'


def configured_notice():
    return (os.environ.get('EDC_SUBJECT_COMMENTS_CAPTURE_ENABLED') == '1'
        and os.environ.get('EDC_SUBJECT_COMMENTS_RATIFIED_NOTICE_SHA256') == NOTICE_SHA256)


def configure_campaign(db, campaign, operator, *, enabled):
    from app.core.permissions import require_grants, grants_for
    from app.evaluation.service import lock_campaign, EvaluationError
    from app.evaluation.campaign_audit import CampaignAudit
    require_grants(grants_for(operator), 'evaluacion.campanas.actualizar')
    campaign = lock_campaign(db, campaign.id)
    if campaign.status != 'DRAFT' or db.scalar(select(EvaluationSession.id).where(EvaluationSession.campaign_id == campaign.id).limit(1)):
        raise EvaluationError(['La función sólo puede configurarse en un borrador sin sesiones.'])
    if enabled and not configured_notice():
        raise EvaluationError(['La captura por asignatura y el aviso requieren habilitación expresa.'])
    row = db.get(SubjectCommentCampaign, campaign.id)
    previous = bool(row and row.enabled)
    row = row or SubjectCommentCampaign(campaign_id=campaign.id)
    row.enabled, row.form_contract = enabled, CONTRACT
    row.notice_version, row.notice_sha256 = NOTICE_VERSION, NOTICE_SHA256
    db.add(row)
    db.add(CampaignAudit(campaign_id=campaign.id, operator_id=operator.id, action='SUBJECT_COMMENT_CONFIG',
        before={'enabled': previous}, after={'enabled': enabled, 'notice_version': NOTICE_VERSION}))
    db.flush()


def freeze_prepared(db, session):
    config = db.get(SubjectCommentCampaign, session.campaign_id)
    # The return-compatible mode disables only new snapshots, not ongoing sessions.
    if not config or not config.enabled or not configured_notice():
        return
    from app.evaluation.service import EvaluationError
    if (config.form_contract, config.notice_version, config.notice_sha256) != (CONTRACT, NOTICE_VERSION, NOTICE_SHA256):
        raise EvaluationError(['El contrato del comentario por asignatura no está disponible.'])
    db.add(SubjectCommentSession(session_id=session.id, enabled=True, form_contract=CONTRACT,
        notice_version=NOTICE_VERSION, notice_sha256=NOTICE_SHA256, notice_text=NOTICE_TEXT))
    db.flush()


def session_contract(db, session):
    row = db.get(SubjectCommentSession, session.id)
    if row is None or not row.enabled:
        return None
    from app.evaluation.service import EvaluationError
    if row.form_contract != CONTRACT or hashlib.sha256(row.notice_text.encode()).hexdigest() != row.notice_sha256:
        raise EvaluationError(['El contrato del comentario por asignatura no está disponible.'])
    return row


def freeze_blocks(db, session, responses):
    config = session_contract(db, session)
    if config is None:
        return
    pg = session.period_group
    for response in responses:
        assignment = response.academic_assignment
        snapshot = {'version': 1, 'assignment_id': assignment.id, 'subject_id': assignment.subject_id,
            'teacher_id': assignment.teacher_id, 'period_group_id': pg.id, 'group_id': pg.group_id,
            'career_id': pg.group.career_id, 'period_id': pg.period_id,
            'subject': assignment.subject.name, 'teacher': assignment.teacher.full_name,
            'group': pg.group.code, 'career': pg.group.career.name, 'period': pg.period.name,
            'form_contract': config.form_contract, 'notice_version': config.notice_version,
            'notice_sha256': config.notice_sha256}
        db.add(SubjectComment(response_id=response.id, context_snapshot=snapshot))
    db.flush()


def lock_comment(db, response):
    row = db.scalar(select(SubjectComment).where(SubjectComment.response_id == response.id)
        .with_for_update().execution_options(populate_existing=True))
    db.expire(response, ['subject_comment'])
    return row


def validate_context(db, session, response):
    config = session_contract(db, session)
    row = response.subject_comment
    from app.evaluation.service import CaptureConflict
    if (row is None) != (config is None):
        raise CaptureConflict(['El contexto del bloque cambió. Recarga la evaluación.'])
    if row:
        c, a, pg = row.context_snapshot, response.academic_assignment, session.period_group
        expected = {'version':1, 'assignment_id':a.id, 'subject_id':a.subject_id, 'teacher_id':a.teacher_id,
            'period_group_id':pg.id,'group_id':pg.group_id,'career_id':pg.group.career_id,'period_id':pg.period_id,
            'form_contract':config.form_contract,'notice_version':config.notice_version,'notice_sha256':config.notice_sha256}
        if any(c.get(k) != v for k, v in expected.items()):
            raise CaptureConflict(['El contexto del bloque cambió. Recarga la evaluación.'])
    return row


def normalized_comment(row, value):
    from app.evaluation.service import AnswerValidationError, EvaluationError
    if row is None:
        if value is not None:
            raise EvaluationError(['Esta sesión no admite comentarios por asignatura.'])
        return None
    if value is None:
        return row.comment
    value = value.replace('\r\n', '\n').replace('\r', '\n')
    if '\x00' in value or len(value) > 500:
        raise AnswerValidationError(['El comentario de la asignatura admite hasta 500 caracteres y no admite caracteres nulos.'])
    return value if value.strip() else None


def assignment_view(response):
    row = response.subject_comment
    if row is None:
        return response.academic_assignment
    c = row.context_snapshot
    return SimpleNamespace(subject=SimpleNamespace(name=c['subject']), teacher=SimpleNamespace(full_name=c['teacher']))
