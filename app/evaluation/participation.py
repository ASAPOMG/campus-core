"""Declared identity, not authentication. Callers own commit/rollback boundaries."""
import hashlib
import hmac
import json
import os
import re

from fastapi import HTTPException
from sqlalchemy import select

from app.admin.models import EvaluationCampaign, EvaluationSession, Group, PeriodGroup
from app.auth.models import User
from app.core.academic_locks import academic_gate
from app.core.config import settings
from app.core.permissions import grants_for, require_grants
from app.evaluation.participation_models import EntryCampaign, EntryGroup, Participation, ParticipationAttempt, ParticipationAudit
from app.evaluation.service import (EvaluationError, campaign_availability_error, get_campaign_or_404,
    get_period_group_or_404, lock_session, now_utc, prepare_evaluation_session, start_public_session)

PILOT_GROUPS=frozenset(('LIA1TM','LIA4TM','LIA7TM','LAD1TM','LAD4TM','LAD7TM'))
REASONS={'GROUP_CORRECTION':'Corrección de grupo','LOST_CAPABILITY':'Pérdida del acceso','OPERATIVE_CORRECTION':'Corrección operativa'}
GENERIC_DUPLICATE='No es posible iniciar otra participación con estos datos. Consulta al responsable.'


def normalize_number(value):
    value=value.strip()
    if not re.fullmatch(r'[0-9]{1,20}',value):
        raise EvaluationError(['Escribe una matrícula de 1 a 20 dígitos, sin espacios interiores.'])
    return value


def signing_key():
    value=os.environ.get('EDC_PARTICIPATION_HMAC_KEY','')
    if not re.fullmatch(r'[0-9a-f]{64}',value) or hmac.compare_digest(value,settings.secret_key):
        raise EvaluationError(['El acceso común no está disponible. Consulta al responsable.'])
    return bytes.fromhex(value)


def digest(domain, *parts):
    payload=json.dumps([domain,*parts],ensure_ascii=True,separators=(',',':')).encode('ascii')
    return hmac.new(signing_key(),payload,hashlib.sha256).hexdigest()


def fingerprint(campaign_id,number):
    return digest('edc:declared-participation:v1',int(campaign_id),normalize_number(number))


def checked_entry(db,campaign_id):
    if os.environ.get('EDC_COMMON_ENABLED')!='1': raise HTTPException(404)
    entry=db.get(EntryCampaign,campaign_id)
    if entry is None or not entry.enabled: raise HTTPException(404)
    if not hmac.compare_digest(entry.key_check,digest('edc:key-check:v1',campaign_id)):
        raise EvaluationError(['La configuración de acceso requiere revisión. No se creó una participación.'])
    return entry


def eligible_groups(db,campaign_id):
    return db.scalars(select(PeriodGroup).join(EntryGroup,EntryGroup.period_group_id==PeriodGroup.id)
        .join(Group,Group.id==PeriodGroup.group_id).join(EvaluationCampaign,EvaluationCampaign.id==EntryGroup.campaign_id)
        .where(EntryGroup.campaign_id==campaign_id,PeriodGroup.period_id==EvaluationCampaign.period_id,
                          PeriodGroup.is_active.is_(True),Group.is_active.is_(True)).order_by(Group.code)).all()


def configure_groups(db, campaign_id, group_ids, *, enabled):
    """Explicit campaign allowlist, never all catalog groups by default."""
    academic_gate(db,shared=True)
    campaign=get_campaign_or_404(db,campaign_id,lock=True)
    if campaign is None: raise EvaluationError(['Convocatoria no encontrada.'])
    ids=set(group_ids)
    groups=db.scalars(select(PeriodGroup).join(Group).where(PeriodGroup.id.in_(ids),
        PeriodGroup.period_id==campaign.period_id,PeriodGroup.is_active.is_(True),Group.is_active.is_(True))).all()
    if {g.id for g in groups}!=ids:
        raise EvaluationError(['Selecciona sólo grupos activos del periodo de la convocatoria.'])
    if enabled and not ids:
        raise EvaluationError(['Selecciona al menos un grupo antes de habilitar el acceso.'])
    entry=db.get(EntryCampaign,campaign_id)
    if entry is None:
        entry=EntryCampaign(campaign_id=campaign_id,key_check=digest('edc:key-check:v1',campaign_id),enabled=False)
        db.add(entry);db.flush()
    elif not hmac.compare_digest(entry.key_check,digest('edc:key-check:v1',campaign_id)):
        raise EvaluationError(['La configuración de acceso requiere revisión.'])
    current={row.period_group_id:row for row in db.scalars(select(EntryGroup).where(EntryGroup.campaign_id==campaign_id))}
    for key,row in current.items():
        if key not in ids: db.delete(row)
    for key in sorted(ids-current.keys()):
        db.add(EntryGroup(campaign_id=campaign_id,period_group_id=key))
    entry.enabled=enabled


def validate_context(db,campaign_id,group_id=None,*,lock=False):
    checked_entry(db,campaign_id)
    campaign=get_campaign_or_404(db,campaign_id,lock=lock)
    if campaign is None or campaign_availability_error(campaign):
        raise EvaluationError(['La convocatoria no permite nuevos accesos en este momento.'])
    if group_id is None: return campaign,None
    groups={g.id:g for g in eligible_groups(db,campaign_id)}
    group=groups.get(group_id)
    if group is None or group.period_id!=campaign.period_id:
        raise EvaluationError(['Selecciona un grupo disponible para esta convocatoria.'])
    return campaign,group


def create_participation(db,campaign_id,number,group_id):
    number=normalize_number(number)
    academic_gate(db,shared=True)
    campaign,group=validate_context(db,campaign_id,group_id,lock=True)
    identity=fingerprint(campaign_id,number)
    if db.scalar(select(Participation.id).where(Participation.campaign_id==campaign_id,Participation.fingerprint==identity)) is not None:
        raise EvaluationError([GENERIC_DUPLICATE])
    participation=Participation(campaign_id=campaign_id,fingerprint=identity)
    db.add(participation); db.flush()
    session,token,_,_=prepare_evaluation_session(db,campaign,group)
    # Confirmation is the start event: preparation alone still fixes no assignments.
    start_public_session(db,session)
    db.add(ParticipationAttempt(participation_id=participation.id,session_id=session.id)); db.flush()
    return participation,session,token


def replace_participation(db,participation_id,group_id,operator,reason,*,expected_attempt_id):
    if reason not in REASONS: raise EvaluationError(['Selecciona un motivo de reemplazo.'])
    # Never trust a stale/detached User supplied by a caller.
    operator=db.scalar(select(User).where(User.id==operator.id).execution_options(populate_existing=True))
    require_grants(grants_for(operator),'evaluacion.sesiones.operar','evaluacion.sesiones.preparar','evaluacion.sesiones.cancelar')
    academic_gate(db,shared=True)
    identity=db.get(Participation,participation_id)
    if identity is None: raise EvaluationError(['Participación no disponible.'])
    campaign,group=validate_context(db,identity.campaign_id,group_id,lock=True)
    # Campaign serializes replacements/admissions. All session writers lock session first.
    attempt=db.scalar(select(ParticipationAttempt).where(ParticipationAttempt.participation_id==participation_id,
        ParticipationAttempt.invalidated_at.is_(None)))
    if attempt is None: raise EvaluationError(['Participación no disponible.'])
    if attempt.id!=expected_attempt_id: raise EvaluationError(['El intento cambió. Recarga antes de continuar.'])
    old=lock_session(db,attempt.session_id)
    identity=db.scalar(select(Participation).where(Participation.id==participation_id).with_for_update().execution_options(populate_existing=True))
    attempt=db.scalar(select(ParticipationAttempt).where(ParticipationAttempt.id==attempt.id).with_for_update().execution_options(populate_existing=True))
    if attempt.invalidated_at is not None: raise EvaluationError(['El intento cambió. Recarga antes de continuar.'])
    if old.status=='COMPLETED' or old.completed_at is not None:
        raise EvaluationError(['Una participación completada no puede reemplazarse.'])
    old.status='CANCELLED'
    attempt.invalidated_at=now_utc(); db.flush()
    new,token,_,_=prepare_evaluation_session(db,campaign,group)
    # Replacement issues a fresh capability, but fixes its scope only when that session starts.
    replacement=ParticipationAttempt(participation_id=identity.id,session_id=new.id)
    db.add(replacement); db.flush()
    db.add(ParticipationAudit(participation_id=identity.id,operator_id=operator.id,
        old_attempt_id=attempt.id,new_attempt_id=replacement.id,reason=reason)); db.flush()
    return new,token


def confirmation_token(campaign_id,number,group_id,csrf):
    payload=json.dumps(['edc:entry-confirm:v1',campaign_id,normalize_number(number),group_id,csrf],separators=(',',':')).encode()
    return hmac.new(settings.secret_key.encode(),payload,hashlib.sha256).hexdigest()
