import os
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.admin.context import admin_context
from app.admin.models import EvaluationCampaign, Group, PeriodGroup
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import register
from app.core.templates import templates
from app.evaluation.participation import configure_groups, EvaluationError
from app.evaluation.participation_models import EntryCampaign, EntryGroup
from app.evaluation import campaign_management as management
from app.evaluation.service import lock_campaign
from app.core.academic_locks import academic_gate

router=APIRouter()
PATH="/admin/evaluaciones/convocatorias/{campaign_id}/grupos"
for method in ("GET","POST"):
    register(method,PATH,"evaluacion.campanas.consultar","evaluacion.campanas.actualizar")


def render(request,db,user,campaign_id,errors=None,selected=None,enabled=None):
    if os.environ.get("EDC_COMMON_ENABLED")!="1": raise HTTPException(404)
    campaign=db.get(EvaluationCampaign,campaign_id)
    if campaign is None: raise HTTPException(404)
    entry=db.get(EntryCampaign,campaign_id)
    if selected is None:
        selected=set(db.scalars(select(EntryGroup.period_group_id).where(EntryGroup.campaign_id==campaign_id)))
    groups=db.scalars(select(PeriodGroup).join(Group).where(PeriodGroup.period_id==campaign.period_id,
        PeriodGroup.is_active.is_(True),Group.is_active.is_(True)).order_by(Group.code)).all()
    return templates.TemplateResponse("evaluation_campaign_groups.html",admin_context(request,user,
        campaign=campaign,groups=groups,selected=selected,
        enabled=enabled if enabled is not None else bool(entry and entry.enabled),errors=errors or []),
        status_code=400 if errors else 200)


@router.get(PATH)
def edit_groups(campaign_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    return render(request,db,user,campaign_id)


@router.post(PATH)
async def save_groups(campaign_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    if os.environ.get("EDC_COMMON_ENABLED")!="1": raise HTTPException(404)
    form=await request.form();raw=form.getlist("group_ids");enabled=form.get("enabled")=="on"
    try:
        if any(not str(x).isascii() or not str(x).isdigit() or len(str(x))>12 for x in raw):
            raise EvaluationError(["Selecciona identificadores de grupo válidos."])
        ids={int(x) for x in raw}
        academic_gate(db)
        campaign=lock_campaign(db,campaign_id)
        if campaign is None:raise HTTPException(404)
        management.ensure_change(db,campaign,'groups');before=management.snapshot(db,campaign)
        configure_groups(db,campaign_id,ids,enabled=enabled)
        management.audit(db,campaign,user,'GROUPS',before);db.commit()
    except EvaluationError as error:
        db.rollback()
        return render(request,db,user,campaign_id,error.errors,
            selected={int(x) for x in raw if str(x).isascii() and str(x).isdigit() and len(str(x))<=12},enabled=enabled)
    return RedirectResponse(f"/admin/evaluaciones/convocatorias/{campaign_id}/grupos?success=1",status_code=303)
