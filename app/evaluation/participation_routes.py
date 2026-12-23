import hmac
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.models import EvaluationSession
from app.auth.models import User
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import register, require_grants, grants_for
from app.core.security import CSRF_COOKIE, SESSION_COOKIE, create_login_csrf_token, create_session_csrf_token
from app.core.templates import templates
from app.evaluation.participation import (EvaluationError, checked_entry, eligible_groups, normalize_number,
    confirmation_token, validate_context, create_participation, replace_participation, fingerprint, REASONS, GENERIC_DUPLICATE)
from app.evaluation.participation_models import Participation, ParticipationAttempt

public_router=APIRouter()
admin_router=APIRouter()
BASE='/admin/evaluaciones/participaciones'
PERMS=('evaluacion.sesiones.operar','evaluacion.sesiones.preparar','evaluacion.sesiones.cancelar')
register('GET',BASE,*PERMS)
register('POST',BASE+'/buscar',*PERMS)
register('POST',BASE+'/{participation_id}/reemplazar',*PERMS)


async def form_data(request:Request): return await request.form()


def private_response(response):
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='same-origin'
    return response


def number_id(value):
    value=str(value)
    return int(value) if value.isascii() and value.isdigit() and len(value)<12 else -1


def render_entry(request,db,campaign_id,*,number='',group_id=-1,confirm=False,errors=None,status=200):
    campaign,_=validate_context(db,campaign_id)
    groups=eligible_groups(db,campaign_id)
    csrf=create_session_csrf_token(request.cookies.get(SESSION_COOKIE)) or request.cookies.get(CSRF_COOKIE) or create_login_csrf_token()
    response=templates.TemplateResponse('evaluation_entry.html',{'request':request,'app_name':settings.app_name,
        'campaign':campaign,'groups':groups,'number':number,'selected_group':next((g for g in groups if g.id==group_id),None),
        'entry_csrf':csrf,'confirm':confirm,'errors':errors or [],
        'confirmation':confirmation_token(campaign_id,number,group_id,csrf) if confirm else ''},status_code=status)
    if not request.cookies.get(CSRF_COOKIE) and not request.cookies.get(SESSION_COOKIE):
        response.set_cookie(CSRF_COOKIE,csrf,httponly=True,samesite='lax',max_age=3600)
    return private_response(response)


@public_router.get('/evaluar/c/{campaign_id}')
def entry(campaign_id:int,request:Request,db:Session=Depends(get_db)):
    try: return render_entry(request,db,campaign_id)
    except EvaluationError:
        return private_response(templates.TemplateResponse('evaluation_public_unavailable.html',{'request':request,'app_name':settings.app_name,'message':'El acceso no está disponible. Consulta al responsable.'},status_code=410))


@public_router.post('/evaluar/c/{campaign_id}/revisar')
def review(campaign_id:int,request:Request,form=Depends(form_data),db:Session=Depends(get_db)):
    number=str(form.get('number','')); group_id=number_id(form.get('group_id',''))
    try:
        number=normalize_number(number); validate_context(db,campaign_id,group_id)
        return render_entry(request,db,campaign_id,number=number,group_id=group_id,confirm=True)
    except EvaluationError as error:
        try: return render_entry(request,db,campaign_id,number='',errors=error.errors,status=400)
        except EvaluationError: raise HTTPException(410,'El acceso no está disponible.') from None


@public_router.post('/evaluar/c/{campaign_id}/confirmar')
def confirm(campaign_id:int,request:Request,form=Depends(form_data),db:Session=Depends(get_db)):
    try:
        number=normalize_number(str(form.get('number',''))); group_id=number_id(form.get('group_id',''))
        expected=confirmation_token(campaign_id,number,group_id,str(form.get('csrf_token','')))
        submitted=str(form.get('confirmation',''))
        if not submitted.isascii() or not hmac.compare_digest(expected,submitted):
            raise EvaluationError(['Revisa y confirma tus datos antes de iniciar.'])
        _,session,token=create_participation(db,campaign_id,number,group_id)
        db.commit()
    except (EvaluationError,IntegrityError) as error:
        db.rollback()
        errors=error.errors if isinstance(error,EvaluationError) else [GENERIC_DUPLICATE]
        try: return render_entry(request,db,campaign_id,errors=errors,status=409)
        except EvaluationError: raise HTTPException(410,'El acceso no está disponible.') from None
    return private_response(RedirectResponse(f'/evaluar/s/{token}',status_code=303))


def require_operator(db,user):
    if os.environ.get('EDC_COMMON_ENABLED')!='1': raise HTTPException(404)
    current=db.scalar(select(User).where(User.id==user.id).execution_options(populate_existing=True))
    require_grants(grants_for(current),*PERMS)
    return current


def render_admin(request,db,user,campaign_id,error=None,token=None,participation_id=None):
    checked_entry(db,campaign_id)
    query=select(Participation,ParticipationAttempt,EvaluationSession)
    query=query.join(ParticipationAttempt,ParticipationAttempt.participation_id==Participation.id)
    query=query.join(EvaluationSession,EvaluationSession.id==ParticipationAttempt.session_id)
    query=query.where(Participation.campaign_id==campaign_id,ParticipationAttempt.invalidated_at.is_(None))
    if participation_id is not None: query=query.where(Participation.id==participation_id)
    rows=db.execute(query.order_by(Participation.id.desc()).limit(100)).all()
    return private_response(templates.TemplateResponse('evaluation_participations.html',{'request':request,'app_name':settings.app_name,
        'current_user':user,'campaign_id':campaign_id,'rows':rows,'groups':eligible_groups(db,campaign_id),'reasons':REASONS,
        'error':error,'replacement_url':str(request.base_url).rstrip('/')+f'/evaluar/s/{token}' if token else None},status_code=400 if error else 200))


@admin_router.get(BASE)
def list_participations(request:Request,campaign_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    require_operator(db,user)
    return render_admin(request,db,user,campaign_id)


@admin_router.post(BASE+'/buscar')
def find_participation(request:Request,form=Depends(form_data),db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    require_operator(db,user); campaign_id=number_id(form.get('campaign_id','')); checked_entry(db,campaign_id)
    try:
        identity=fingerprint(campaign_id,str(form.get('number','')))
        found=db.scalar(select(Participation).where(Participation.campaign_id==campaign_id,Participation.fingerprint==identity))
    except EvaluationError:
        return render_admin(request,db,user,campaign_id,error='No se pudo localizar la participación.')
    return render_admin(request,db,user,campaign_id,error=None if found else 'No se pudo localizar la participación.',participation_id=found.id if found else -1)


@admin_router.post(BASE+'/{participation_id}/reemplazar')
def replace(participation_id:int,request:Request,form=Depends(form_data),db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    operator=require_operator(db,user)
    identity=db.get(Participation,participation_id)
    if identity is None: raise HTTPException(404)
    campaign_id=identity.campaign_id
    try:
        _,token=replace_participation(db,participation_id,number_id(form.get('group_id','')),operator,str(form.get('reason','')),
            expected_attempt_id=number_id(form.get('attempt_id','')))
        db.commit()
    except (EvaluationError,IntegrityError) as error:
        db.rollback()
        return render_admin(request,db,user,campaign_id,error=error.errors[0] if isinstance(error,EvaluationError) else 'El intento cambió; recarga antes de continuar.')
    return render_admin(request,db,user,campaign_id,token=token)
