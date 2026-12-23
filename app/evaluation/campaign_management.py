"""Ordinary administration under existing grants and the academic transaction gate."""
import base64
from dataclasses import asdict
from datetime import datetime,timezone
import hashlib
import hmac
import json
import os
import secrets
import time
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.admin.models import EvaluationCampaign,EvaluationSession,PeriodGroup,Group
from app.core.config import settings
from app.evaluation import service
from app.evaluation.campaign_audit import CampaignAudit
from app.evaluation.institutional_models import CampaignExtension
from app.evaluation.participation_models import EntryCampaign,EntryGroup

ZONE=ZoneInfo(settings.campus_timezone)


def local_input(value):return value.astimezone(ZONE).strftime('%Y-%m-%dT%H:%M')
def local_display(value):return value.astimezone(ZONE).strftime('%d/%m/%Y %H:%M')+' · '+ZONE.key


def to_utc(value):
    try:
        parsed=datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            first=parsed.replace(tzinfo=ZONE,fold=0);second=parsed.replace(tzinfo=ZONE,fold=1)
            if first.utcoffset()!=second.utcoffset() or first.astimezone(timezone.utc).astimezone(ZONE).replace(tzinfo=None)!=parsed:
                raise ValueError
            parsed=first
        return parsed.astimezone(timezone.utc)
    except (ValueError,TypeError):raise service.EvaluationError(['Indica una fecha y hora local válidas para la zona horaria seleccionada.']) from None


def snapshot(db,campaign):
    if campaign is None:return {}
    extra=db.get(CampaignExtension,campaign.id);entry=db.get(EntryCampaign,campaign.id)
    return {'id':campaign.id,'period_id':campaign.period_id,'name':campaign.name,'status':campaign.status,
        'starts_at':campaign.starts_at.isoformat(),'ends_at':campaign.ends_at.isoformat(),
        'instrument_version_id':campaign.instrument_version_id,
        'group_ids':sorted(db.scalars(select(EntryGroup.period_group_id).where(EntryGroup.campaign_id==campaign.id)).all()),
        'entry_enabled':bool(entry and entry.enabled),'coordinator_version_id':extra.coordinator_version_id if extra else None,
        'coordinator_scope':extra.coordinator_scope if extra else 'LEGACY_CAREER','comment_enabled':bool(extra and extra.comment_enabled)}


def audit(db,campaign,user,action,before,*,request_key=None):
    db.flush();after=snapshot(db,campaign)
    if before!=after:
        db.add(CampaignAudit(campaign_id=campaign.id,operator_id=user.id,action=action,before=before,after=after,request_key=request_key))
        db.flush()


def ensure_change(db,campaign,kind):
    if campaign.status=='CLOSED':raise service.EvaluationError(['La convocatoria está cerrada y no admite modificaciones. Crea otra convocatoria.'])
    if kind=='dates':
        used=db.scalar(select(EvaluationSession.id).where(EvaluationSession.campaign_id==campaign.id).limit(1))
        if used is not None or (campaign.status=='OPEN' and service.now_utc()>=campaign.starts_at):
            raise service.EvaluationError(['Las fechas quedan bloqueadas al comenzar la vigencia abierta o existir una sesión.'])
    if kind=='instrument' and campaign.status!='DRAFT':
        raise service.EvaluationError(['Los instrumentos quedan bloqueados al abrir la convocatoria.'])


def values_for(db,campaign=None):
    data=snapshot(db,campaign)
    return {'group_ids':[str(v) for v in data.get('group_ids',[])],'entry_enabled':data.get('entry_enabled',False),
        'coordinator_version_id':str(data.get('coordinator_version_id') or ''),
        'coordinator_scope':data.get('coordinator_scope','GROUP') if campaign else 'GROUP',
        'comment_enabled':data.get('comment_enabled',True)}


def validate(db,form,extra,campaign=None):
    normalized=service.CampaignFormData(form.period_id,form.name,to_utc(form.starts_at).isoformat(),to_utc(form.ends_at).isoformat(),form.instrument_version_id)
    period,name,start,end,version=service.validate_campaign_form(db,normalized)
    if campaign:
        before=snapshot(db,campaign);ensure_change(db,campaign,'general')
        if start!=campaign.starts_at or end!=campaign.ends_at:ensure_change(db,campaign,'dates')
        if (version.id if version else None)!=campaign.instrument_version_id:ensure_change(db,campaign,'instrument')
        service.ensure_campaign_period_is_changeable(db,campaign,period.id)
        service.ensure_campaign_version_is_changeable(db,campaign,version.id if version else None)
    raw=extra.get('group_ids',[])
    if any(not str(v).isascii() or not str(v).isdigit() or len(str(v))>10 for v in raw):
        raise service.EvaluationError(['Selecciona grupos válidos.'])
    ids={int(v) for v in raw}
    groups=db.scalars(select(PeriodGroup).join(Group).where(PeriodGroup.id.in_(ids),PeriodGroup.period_id==period.id,
        PeriodGroup.is_active.is_(True),Group.is_active.is_(True)).order_by(Group.code)).all()
    if {g.id for g in groups}!=ids or (extra['entry_enabled'] and not ids):
        raise service.EvaluationError(['Selecciona los grupos activos del periodo para el acceso común.'])
    from app.admin.models import EvaluationInstrumentVersion
    coordinator=None
    if extra.get('coordinator_version_id'):
        value=str(extra['coordinator_version_id'])
        if not value.isascii() or not value.isdigit():raise service.EvaluationError(['Selecciona una versión de coordinación válida.'])
        coordinator=db.get(EvaluationInstrumentVersion,int(value))
        from app.evaluation.institutional import coordinator_questions,proposal_publication_gate
        questions=coordinator_questions(db,coordinator.id) if coordinator else []
        if coordinator is None or coordinator.status!='PUBLISHED' or len(questions)!=2 or any(q.question_type!='SCALE' for q in questions):
            raise service.EvaluationError(['Coordinación requiere una versión publicada de dos preguntas.'])
        proposal_publication_gate(db,coordinator)
        if version and coordinator.instrument_id==version.instrument_id:raise service.EvaluationError(['Utiliza instrumentos separados para docentes y coordinación.'])
    if extra.get('coordinator_scope') not in ('GROUP','LEGACY_CAREER'):raise service.EvaluationError(['Selecciona una cobertura válida.'])
    coverage=[]
    if coordinator:
        from app.evaluation.institutional_models import Coordinator,CoordinatorCoverage
        for group in groups:
            query=select(Coordinator.full_name).join(CoordinatorCoverage,Coordinator.id==CoordinatorCoverage.coordinator_id).where(
                Coordinator.is_active.is_(True),CoordinatorCoverage.is_active.is_(True),CoordinatorCoverage.scope==extra['coordinator_scope'])
            if extra['coordinator_scope']=='GROUP':query=query.where(CoordinatorCoverage.period_group_id==group.id)
            else:query=query.where(CoordinatorCoverage.period_id==period.id,CoordinatorCoverage.career_id==group.group.career_id)
            names=db.scalars(query).all()
            coverage.append({'group':group.group.code,'name':names[0] if len(names)==1 else 'Cobertura pendiente o ambigua'})
    return {'period':period,'name':name,'start':start,'end':end,'version':version,'groups':groups,'coordinator':coordinator,'coverage':coverage}


def confirmation(user,form,extra,before,campaign_id):
    payload={'user_id':user.id,'form':asdict(form),'extra':extra,'before':before,'campaign_id':campaign_id,
        'expires':int(time.time())+900,'nonce':secrets.token_hex(16)}
    raw=json.dumps(payload,sort_keys=True,separators=(',',':')).encode()
    signature=hmac.new(settings.secret_key.encode(),b'campaign-review:v1:'+raw,hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(raw).decode()+'.'+signature


def verify_confirmation(token,user,form,extra,before,campaign_id):
    try:
        encoded,submitted=token.rsplit('.',1)
        if len(token)>24000 or not token.isascii():raise ValueError
        raw=base64.urlsafe_b64decode(encoded);data=json.loads(raw)
        expected=hmac.new(settings.secret_key.encode(),b'campaign-review:v1:'+raw,hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected,submitted) or data['expires']<time.time():raise ValueError
        if any(data[k]!=value for k,value in {'user_id':user.id,'form':asdict(form),'extra':extra,'before':before,'campaign_id':campaign_id}.items()):raise ValueError
    except (ValueError,KeyError,TypeError,UnicodeDecodeError):
        raise service.EvaluationError(['La revisión cambió o venció. Revisa nuevamente antes de guardar.']) from None
    return hashlib.sha256(token.encode()).hexdigest()


def apply(db,user,form,extra,campaign,validated,request_key):
    before=snapshot(db,campaign)
    if campaign is None:
        campaign=EvaluationCampaign(status='DRAFT');db.add(campaign)
    campaign.period_id=validated['period'].id;campaign.name=validated['name']
    campaign.starts_at=validated['start'];campaign.ends_at=validated['end']
    campaign.instrument_version_id=validated['version'].id if validated['version'] else None
    db.flush()
    from app.evaluation.participation import configure_groups
    from app.evaluation.coordinator_service import configure_campaign_coordination
    if os.environ.get('EDC_COMMON_ENABLED')=='1':
        configure_groups(db,campaign.id,{g.id for g in validated['groups']},enabled=extra['entry_enabled'])
    elif extra['entry_enabled'] or validated['groups']:
        raise service.EvaluationError(['El acceso común no está habilitado en esta instalación.'])
    config=configure_campaign_coordination(db,campaign.id,validated['coordinator'].id if validated['coordinator'] else None,extra['coordinator_scope'])
    if config.comment_enabled!=extra['comment_enabled'] and db.scalar(select(EvaluationSession.id).where(
        EvaluationSession.campaign_id==campaign.id,EvaluationSession.started_at.is_not(None)).limit(1)) is not None:
        raise service.EvaluationError(['El comentario queda bloqueado desde el inicio de la primera sesión.'])
    config.comment_enabled=extra['comment_enabled'];db.flush()
    audit(db,campaign,user,'CREATE' if not before else 'UPDATE',before,request_key=request_key)
    return campaign
