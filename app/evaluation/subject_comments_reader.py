"""Private subject reader with a separate, explicit campaign/type allowlist."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session
from app.admin.context import admin_context
from app.admin.models import EvaluationCampaign, EvaluationResponse, EvaluationSession
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import grants_for, register, require_grants
from app.core.templates import templates
from app.evaluation.campaign_audit import CampaignAudit
from app.evaluation.comments import PATH as GENERAL_PATH, PERMISSION, PRIVATE_HEADERS, WHITESPACE, PAGE_SIZE, reader_binding, positive_id, private_error
from app.evaluation.subject_comment_models import SubjectComment

PATH = GENERAL_PATH + '/asignaturas'
APPROVED = 'EDC_SUBJECT_COMMENTS_APPROVED_CAMPAIGNS'
router = APIRouter()
register('GET', PATH, PERMISSION)


def available(user):
    try:
        user_id, email, campaigns = reader_binding(APPROVED)
        return user.is_active and user_id == user.id == 2 and email == user.email.lower() and bool(campaigns)
    except HTTPException:
        return False


@router.get(PATH)
def subject_comments(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        user_id, email, approved = reader_binding(APPROVED)
        current = db.scalar(select(User).where(User.id == user.id).with_for_update(read=True)
            .execution_options(populate_existing=True))
        require_grants(grants_for(current), PERMISSION)
        if current.id != 2 or current.id != user_id or current.email.lower() != email:
            raise HTTPException(403, 'Consulta no habilitada.')
        pairs = list(request.query_params.multi_items())
        if any(k not in {'campaign_id', 'page'} for k, _ in pairs) or len(dict(pairs)) != len(pairs):
            return private_error('Selección no válida.', 400)
        try:
            selected = positive_id(request.query_params['campaign_id']) if 'campaign_id' in request.query_params else None
            number = positive_id(request.query_params.get('page', '1'))
        except ValueError:
            return private_error('Selección no válida.', 400)
        campaigns = db.execute(select(EvaluationCampaign.id, EvaluationCampaign.name)
            .where(EvaluationCampaign.id.in_(approved)).order_by(EvaluationCampaign.id)).all()
        ids = {row.id for row in campaigns}
        if not ids or (selected is not None and selected not in ids):
            return private_error('Consulta no habilitada.', 403)
        values, pages = [], 1
        if selected is not None:
            query = select(SubjectComment.comment,
                SubjectComment.context_snapshot['subject'].astext.label('subject'),
                SubjectComment.context_snapshot['teacher'].astext.label('teacher'))\
                .join(EvaluationResponse, EvaluationResponse.id == SubjectComment.response_id)\
                .join(EvaluationSession, EvaluationSession.id == EvaluationResponse.evaluation_session_id)\
                .where(EvaluationSession.campaign_id == selected, EvaluationSession.status == 'COMPLETED',
                    EvaluationSession.completed_at.is_not(None), EvaluationResponse.completed_at.is_not(None),
                    SubjectComment.comment.is_not(None), func.length(func.btrim(SubjectComment.comment, WHITESPACE)) > 0)
            count = db.scalar(select(func.count()).select_from(query.subquery()))
            pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
            if number > pages:
                return private_error('Selección no válida.', 400)
            values = db.execute(query.order_by(func.md5(cast(SubjectComment.response_id, String)))
                .offset((number - 1) * PAGE_SIZE).limit(PAGE_SIZE)).all()
        elif number != 1:
            return private_error('Selección no válida.', 400)
        db.add(CampaignAudit(campaign_id=selected or min(ids), operator_id=current.id,
            action='SUBJECT_COMMENTS_VIEW' if selected else 'SUBJECT_COMMENTS_INDEX', before={},
            after={'page':number, 'comment_type':'subject'} if selected else {'comment_type':'subject'}))
        db.flush()
        response = templates.TemplateResponse('evaluation_subject_comments.html', admin_context(request, current,
            campaigns=campaigns, campaign_id=selected, comments=values, page=number, pages=pages), headers=PRIVATE_HEADERS)
        db.commit()
        return response
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        return private_error('No se pudo habilitar la consulta. Intenta más tarde.', 503)
