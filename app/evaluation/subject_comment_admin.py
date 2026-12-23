"""Explicit opt-in for a new draft, under existing campaign permissions."""
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.responses import RedirectResponse
from sqlalchemy import select
from app.admin.context import admin_context
from app.admin.models import EvaluationCampaign, EvaluationSession
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import register
from app.core.templates import templates
from app.evaluation.institutional import signature, verify_state
from app.evaluation.service import lock_campaign, EvaluationError
from app.evaluation.subject_comment_models import SubjectCommentCampaign
from app.evaluation import subject_comments as subject

PATH = '/admin/evaluaciones/convocatorias/{campaign_id}/comentarios-asignatura'
router = APIRouter()
register('GET',PATH,'evaluacion.campanas.consultar','evaluacion.campanas.actualizar')
register('POST',PATH,'evaluacion.campanas.actualizar')


def state(db, campaign):
    config = db.get(SubjectCommentCampaign,campaign.id)
    return signature('subject-comment-config:v1',[campaign.id,campaign.status,
        [config.enabled,config.form_contract,config.notice_version,config.notice_sha256] if config else None,
        subject.configured_notice()])


@router.get(PATH)
def edit(campaign_id:int,request:Request,db=Depends(get_db),user:User=Depends(get_current_user)):
    campaign = db.get(EvaluationCampaign,campaign_id)
    if campaign is None: raise HTTPException(404)
    config = db.get(SubjectCommentCampaign,campaign_id)
    used = db.scalar(select(EvaluationSession.id).where(EvaluationSession.campaign_id==campaign_id).limit(1)) is not None
    return templates.TemplateResponse('evaluation_subject_comment_config.html',admin_context(request,user,
        campaign=campaign,enabled=bool(config and config.enabled),state_token=state(db,campaign),
        available=subject.configured_notice(),editable=campaign.status=='DRAFT' and not used,
        notice_version=subject.NOTICE_VERSION,notice_text=subject.NOTICE_TEXT))


@router.post(PATH)
async def update(campaign_id:int,request:Request,db=Depends(get_db),user:User=Depends(get_current_user)):
    form = await request.form()
    campaign = lock_campaign(db,campaign_id)
    if campaign is None: raise HTTPException(404)
    try:
        verify_state(str(form.get('state_token','')),state(db,campaign))
        subject.configure_campaign(db,campaign,user,enabled=form.get('enabled')=='1')
        db.commit()
    except EvaluationError:
        db.rollback()
        raise HTTPException(409,'La configuración cambió o no está habilitada para esta convocatoria.') from None
    return RedirectResponse(f'/admin/evaluaciones/convocatorias/{campaign_id}/comentarios-asignatura',status_code=303)
