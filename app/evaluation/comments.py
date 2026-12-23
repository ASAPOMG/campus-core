"""Private, explicitly bound reader. Audit and authorization precede delivery."""
import os
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session
from starlette.responses import PlainTextResponse

from app.admin.context import admin_context
from app.admin.models import EvaluationCampaign, EvaluationSession
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import grants_for, register, require_grants
from app.core.templates import templates
from app.evaluation.campaign_audit import CampaignAudit
from app.evaluation.institutional_models import SessionExtension


router = APIRouter()
PATH = "/admin/evaluaciones/comentarios"
PERMISSION = "evaluacion.comentarios.consultar"
PAGE_SIZE = 10
WHITESPACE = "".join(chr(value) for value in (
    9, 10, 11, 12, 13, 28, 29, 30, 31, 32, 133, 160, 5760,
    *range(8192, 8203), 8232, 8233, 8239, 8287, 12288))
register("GET", PATH, PERMISSION)
register("GET", PATH + "/descargar", PERMISSION)

PRIVATE_HEADERS = {
    "Cache-Control": "no-store, private, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "X-Content-Type-Options": "nosniff",
    "Vary": "Cookie",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
}


def positive_id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        raise ValueError
    return int(value)


def reader_binding(campaigns_key="EDC_COMMENTS_APPROVED_CAMPAIGNS"):
    """No default identity and no implicit approval of historical campaigns."""
    try:
        user_id = positive_id(os.environ.get("EDC_COMMENTS_READER_USER_ID", ""))
        email = os.environ.get("EDC_COMMENTS_READER_EMAIL", "").strip().lower()
        if not email or "@" not in email:
            raise ValueError
        campaign_ids = {positive_id(v) for v in os.environ.get(campaigns_key, "").split(",")}
    except ValueError:
        raise HTTPException(403, "Consulta no habilitada.") from None
    return user_id, email, campaign_ids


def private_error(message, status):
    return PlainTextResponse(message, status_code=status, headers=PRIVATE_HEADERS)


@router.get(PATH + "/descargar")
def download_comments(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        user_id, email, approved = reader_binding()
        current = db.scalar(select(User).where(User.id == user.id).with_for_update(read=True)
                            .execution_options(populate_existing=True))
        require_grants(grants_for(current), PERMISSION)
        if current.id != user_id or current.email.lower() != email:
            raise HTTPException(403, "Consulta no habilitada.")
        pairs = list(request.query_params.multi_items())
        if len(pairs) != 1 or pairs[0][0] != "campaign_id":
            return private_error("Selección no válida.", 400)
        try:
            selected = positive_id(request.query_params["campaign_id"])
        except ValueError:
            return private_error("Selección no válida.", 400)
        campaign = db.execute(select(EvaluationCampaign.id, EvaluationCampaign.name).where(
            EvaluationCampaign.id == selected, EvaluationCampaign.id.in_(approved))).one_or_none()
        if campaign is None:
            return private_error("Consulta no habilitada.", 403)
        query = select(SessionExtension.comment).join(EvaluationSession,
            EvaluationSession.id == SessionExtension.session_id).where(
                EvaluationSession.campaign_id == selected,
                EvaluationSession.status == "COMPLETED",
                EvaluationSession.completed_at.is_not(None),
                SessionExtension.comment.is_not(None),
                func.length(func.btrim(SessionExtension.comment, WHITESPACE)) > 0)
        values = db.scalars(query.order_by(func.md5(cast(SessionExtension.session_id, String)))).all()
        db.add(CampaignAudit(campaign_id=selected, operator_id=current.id, action="COMMENTS_EXPORT",
            before={}, after={"count": len(values), "format": "txt"}))
        db.flush()
        content = ("Comentarios generales\n" + campaign.name + "\n\n"
                   + "Los comentarios pueden contener datos personales. Uso restringido; no distribuir sin autorización.\n\n")
        content += "\n\n".join(f"Comentario {index}:\n{value}" for index, value in enumerate(values, 1))
        db.commit()
        return PlainTextResponse(content, headers={**PRIVATE_HEADERS,
            "Content-Disposition": f'attachment; filename="comentarios-evaluacion-{selected}.txt"'})
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return private_error("No se pudo habilitar la descarga. Intenta más tarde.", 503)


@router.get(PATH)
def comments(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        user_id, email, approved = reader_binding()
        current = db.scalar(select(User).where(User.id == user.id).with_for_update(read=True)
                            .execution_options(populate_existing=True))
        require_grants(grants_for(current), PERMISSION)
        if current.id != user_id or current.email.lower() != email:
            raise HTTPException(403, "Consulta no habilitada.")
        pairs = list(request.query_params.multi_items())
        if any(k not in {"campaign_id", "page"} for k, _ in pairs) or len(pairs) != len(dict(pairs)):
            return private_error("Selecci\u00f3n no v\u00e1lida.", 400)
        try:
            selected = positive_id(request.query_params["campaign_id"]) if "campaign_id" in request.query_params else None
            page = positive_id(request.query_params.get("page", "1"))
        except ValueError:
            return private_error("Selecci\u00f3n no v\u00e1lida.", 400)
        campaigns = db.execute(select(EvaluationCampaign.id, EvaluationCampaign.name)
                               .where(EvaluationCampaign.id.in_(approved)).order_by(EvaluationCampaign.id)).all()
        ids = {row.id for row in campaigns}
        if not ids or (selected is not None and selected not in ids):
            return private_error("Consulta no habilitada.", 403)
        values, pages = [], 1
        if selected is not None:
            query = select(SessionExtension.comment).join(EvaluationSession,
                EvaluationSession.id == SessionExtension.session_id).where(
                    EvaluationSession.campaign_id == selected,
                    EvaluationSession.status == "COMPLETED",
                    EvaluationSession.completed_at.is_not(None),
                    SessionExtension.comment.is_not(None),
                    func.length(func.btrim(SessionExtension.comment, WHITESPACE)) > 0)
            count = db.scalar(select(func.count()).select_from(query.subquery()))
            pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
            if page > pages:
                return private_error("Selecci\u00f3n no v\u00e1lida.", 400)
            # Stable non-chronological ordering; no key, time or identity reaches HTML.
            values = db.scalars(query.order_by(func.md5(cast(SessionExtension.session_id, String)))
                                .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
        elif page != 1:
            return private_error("Selecci\u00f3n no v\u00e1lida.", 400)
        db.add(CampaignAudit(campaign_id=selected if selected is not None else min(ids),
            operator_id=current.id, action="COMMENTS_VIEW" if selected is not None else "COMMENTS_INDEX",
            before={}, after={"page": page} if selected is not None else {}))
        db.flush()
        from app.evaluation.subject_comments_reader import available
        response = templates.TemplateResponse("evaluation_comments.html", admin_context(request, current,
            campaigns=campaigns, campaign_id=selected, comments=values, page=page, pages=pages,
            subject_comments_available=available(current)),
            headers=PRIVATE_HEADERS)
        db.commit()
        return response
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        # Never serialize database/renderer exceptions, SQL parameters or contents.
        try:
            db.rollback()
        except Exception:
            pass
        return private_error("No se pudo habilitar la consulta. Intenta m\u00e1s tarde.", 503)
