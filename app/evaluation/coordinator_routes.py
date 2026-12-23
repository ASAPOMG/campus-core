from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.admin.context import admin_context
from app.admin.models import EvaluationCampaign, EvaluationInstrumentVersion, EvaluationScale, EvaluationSession, Group, PeriodGroup
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import register
from app.core.templates import templates
from app.evaluation.coordinator_service import (configure_campaign_coordination, coverage_state,
    create_group_coverage, deactivate_coverage, replace_coverage, save_coordinator_identity)
from app.evaluation.institutional import coordinator_results
from app.evaluation.institutional_models import CampaignExtension, Coordinator, CoordinatorCoverage, CoordinatorResponse
from app.evaluation.results_analysis import display_score
from app.evaluation.service import CaptureConflict, EvaluationError

router = APIRouter()
BASE = "/admin/evaluaciones/coordinacion"
CONFIG = "/admin/evaluaciones/convocatorias/{campaign_id}/coordinacion"
for method, suffix in (("GET", ""), ("POST", "/coordinadores"), ("POST", "/coordinadores/{coordinator_id}"),
                       ("POST", "/coberturas"), ("POST", "/coberturas/{coverage_id}/sustituir"),
                       ("POST", "/coberturas/{coverage_id}/desactivar")):
    register(method, BASE + suffix, "evaluacion.coordinacion.administrar")
register("GET", BASE + "/resultados", "evaluacion.coordinacion.resultados.consultar")
for method in ("GET", "POST"):
    register(method, CONFIG, "evaluacion.campanas.consultar", "evaluacion.campanas.actualizar")


def identifier(value):
    value = str(value)
    if not value.isascii() or not value.isdigit() or not 1 <= len(value) <= 12 or int(value) < 1:
        raise EvaluationError(["Selecciona un identificador válido."])
    return int(value)


def management_page(request, db, user, *, errors=None, submitted=None, status=200):
    people = db.scalars(select(Coordinator).order_by(Coordinator.full_name, Coordinator.id)).all()
    groups = db.scalars(select(PeriodGroup).join(Group).where(PeriodGroup.is_active.is_(True),
        Group.is_active.is_(True)).order_by(PeriodGroup.period_id.desc(), Group.code)).all()
    coverages = db.scalars(select(CoordinatorCoverage).order_by(CoordinatorCoverage.id.desc())).all()
    return templates.TemplateResponse("evaluation_coordination.html", admin_context(request, user,
        people=people, people_by_id={p.id:p for p in people}, groups=groups,
        all_groups={g.id:g for g in db.scalars(select(PeriodGroup))}, coverages=coverages,
        coverage_state=coverage_state, submitted=submitted or {}, errors=errors or []), status_code=status)


@router.get(BASE)
def management(request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return management_page(request, db, user)


async def mutate(request, db, user, operation, **ids):
    form = await request.form()
    try:
        if operation == "identity":
            save_coordinator_identity(db, user, str(form.get("name", "")),
                coordinator_id=ids.get("coordinator_id"), is_active=form.get("is_active") == "on")
        elif operation == "create":
            create_group_coverage(db, user, identifier(form.get("coordinator_id", "")),
                identifier(form.get("period_group_id", "")), str(form.get("reason", "")))
        elif operation == "replace":
            replace_coverage(db, user, ids["coverage_id"], identifier(form.get("coordinator_id", "")),
                str(form.get("reason", "")), str(form.get("state_token", "")))
        else:
            deactivate_coverage(db, user, ids["coverage_id"], str(form.get("reason", "")), str(form.get("state_token", "")))
        db.commit()
    except EvaluationError as error:
        db.rollback()
        return management_page(request, db, user, errors=error.errors, submitted=dict(form),
            status=409 if isinstance(error, CaptureConflict) else 400)
    except IntegrityError:
        db.rollback()
        return management_page(request, db, user, errors=["La cobertura cambió o ya existe. Recarga antes de continuar."],
            submitted=dict(form), status=409)
    return RedirectResponse(BASE + "?success=1", status_code=303)


@router.post(BASE + "/coordinadores")
async def create_identity(request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return await mutate(request, db, user, "identity")


@router.post(BASE + "/coordinadores/{coordinator_id}")
async def update_identity(coordinator_id:int, request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return await mutate(request, db, user, "identity", coordinator_id=coordinator_id)


@router.post(BASE + "/coberturas")
async def create_coverage(request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return await mutate(request, db, user, "create")


@router.post(BASE + "/coberturas/{coverage_id}/sustituir")
async def substitute(coverage_id:int, request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return await mutate(request, db, user, "replace", coverage_id=coverage_id)


@router.post(BASE + "/coberturas/{coverage_id}/desactivar")
async def deactivate(coverage_id:int, request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return await mutate(request, db, user, "deactivate", coverage_id=coverage_id)


def config_page(request, db, user, campaign_id, *, errors=None, submitted=None):
    campaign = db.get(EvaluationCampaign, campaign_id)
    if campaign is None: raise HTTPException(404)
    config = db.get(CampaignExtension, campaign_id)
    values = submitted if submitted is not None else {
        "enabled": bool(config and config.coordinator_version_id),
        "version_id": str(config.coordinator_version_id or "") if config else "",
        "scope": config.coordinator_scope if config else "GROUP"}
    versions = db.scalars(select(EvaluationInstrumentVersion).where(EvaluationInstrumentVersion.status == "PUBLISHED")
        .order_by(EvaluationInstrumentVersion.id)).all()
    return templates.TemplateResponse("evaluation_campaign_coordination.html", admin_context(request, user,
        campaign=campaign, values=values, versions=versions, errors=errors or []), status_code=400 if errors else 200)


@router.get(CONFIG)
def campaign_config(campaign_id:int, request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    return config_page(request, db, user, campaign_id)


@router.post(CONFIG)
async def save_campaign_config(campaign_id:int, request:Request, db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    form = await request.form()
    values = {"enabled": form.get("enabled") == "on", "version_id": str(form.get("version_id", "")),
              "scope": str(form.get("scope", ""))}
    try:
        from app.core.academic_locks import academic_gate
        from app.evaluation import campaign_management as management
        from app.evaluation.service import lock_campaign
        academic_gate(db);campaign=lock_campaign(db,campaign_id)
        if campaign is None:raise HTTPException(404)
        management.ensure_change(db,campaign,'general');before=management.snapshot(db,campaign)
        version = identifier(values["version_id"]) if values["enabled"] else None
        configure_campaign_coordination(db, campaign_id, version, values["scope"])
        management.audit(db,campaign,user,'COORDINATION',before);db.commit()
    except EvaluationError as error:
        db.rollback()
        return config_page(request, db, user, campaign_id, errors=error.errors, submitted=values)
    except IntegrityError:
        db.rollback()
        return config_page(request, db, user, campaign_id,
            errors=["La configuración cambió. Recarga antes de continuar."], submitted=values)
    return RedirectResponse(f"/admin/evaluaciones/convocatorias/{campaign_id}/coordinacion?success=1", status_code=303)


@router.get(BASE + "/resultados")
def results(request:Request, campaign_id:str="", version_id:str="",
            db:Session=Depends(get_db), user:User=Depends(get_current_user)):
    errors = []
    try:
        campaign_id = identifier(campaign_id) if campaign_id else None
        version_id = identifier(version_id) if version_id else None
    except EvaluationError as error:
        errors.extend(error.errors)
        campaign_id, version_id = None, None
    campaigns = db.scalars(select(EvaluationCampaign).join(CampaignExtension).where(
        CampaignExtension.coordinator_version_id.is_not(None)).order_by(EvaluationCampaign.id.desc())).all()
    campaign = next((c for c in campaigns if c.id == campaign_id), None)
    versions, rows = [], []
    if campaign is not None:
        ids = set(db.scalars(select(CoordinatorResponse.instrument_version_id).join(
            EvaluationSession, EvaluationSession.id == CoordinatorResponse.session_id)
            .where(EvaluationSession.campaign_id == campaign.id)))
        ids.add(db.get(CampaignExtension, campaign.id).coordinator_version_id)
        versions = db.scalars(select(EvaluationInstrumentVersion).where(EvaluationInstrumentVersion.id.in_(ids))
            .order_by(EvaluationInstrumentVersion.id)).all()
        if version_id is None and len(versions) == 1:
            version_id = versions[0].id
        if version_id is not None and version_id in ids:
            rows = coordinator_results(db, campaign.id, version_id)
            for row in rows:
                row["formatted_score"] = display_score(row["score"])
        elif version_id is not None:
            errors.append("Selecciona una versión de coordinación de esa convocatoria.")
    elif campaign_id is not None:
        errors.append("Selecciona una convocatoria con coordinación habilitada.")
    people = {p.id:p for p in db.scalars(select(Coordinator).where(Coordinator.id.in_({r['coordinator_id'] for r in rows})))} if rows else {}
    scales = {s.id:s for s in db.scalars(select(EvaluationScale).where(EvaluationScale.id.in_({r['scale_id'] for r in rows})))} if rows else {}
    return templates.TemplateResponse("evaluation_coordination_results.html", admin_context(request, user,
        campaigns=campaigns, versions=versions, campaign_id=campaign_id, version_id=version_id,
        rows=rows, people=people, scales=scales, errors=errors), status_code=400 if errors else 200)
