from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import PlainTextResponse
from starlette.routing import Match
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.admin.careers_routes import router as careers_router
from app.admin.academic_assignments import summarize_period_group
from app.admin.academic_assignments_routes import router as academic_assignments_router
from app.admin.groups_routes import router as groups_router
from app.admin.models import AcademicPeriod, Career, EvaluationCampaign, EvaluationSession, Group, PeriodGroup, Subject, Teacher
from app.admin.period_groups_routes import router as period_groups_router
from app.admin.routes import router as admin_router
from app.admin.study_plans_routes import router as study_plans_router
from app.admin.subjects_routes import router as subjects_router
from app.admin.teachers_routes import router as teachers_router
from app.auth.models import User
from app.auth.routes import router as auth_router
from app.core.config import settings
from app.core.csrf import validate_csrf_request
from app.core.database import SessionLocal, get_db
from app.core.deps import get_current_user
from app.core.logging import configure_access_log_privacy
from app.core.templates import templates
from app.core.permissions import ROUTE_POLICIES, grants_for, policy_allowed, allowed
from app.core.security import SESSION_COOKIE
from app.evaluation.routes import router as evaluation_router
from app.evaluation.admin_routes import router as evaluation_admin_router
from app.evaluation.instruments_routes import router as evaluation_instruments_router
from app.evaluation.coordinator_routes import router as coordinator_router
from app.evaluation.comments import router as comments_router, PATH as COMMENTS_PATH, PRIVATE_HEADERS
from app.evaluation.subject_comments_reader import router as subject_comments_router, PATH as SUBJECT_COMMENTS_PATH
from app.evaluation.subject_comment_admin import router as subject_comment_admin_router

def create_app() -> FastAPI:
    configure_access_log_privacy()
    app = FastAPI(title=settings.app_name)
    app.mount("/static", StaticFiles(directory="app/static"), name="static")

    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(academic_assignments_router)
    app.include_router(careers_router)
    app.include_router(groups_router)
    app.include_router(period_groups_router)
    app.include_router(teachers_router)
    app.include_router(subjects_router)
    app.include_router(study_plans_router)
    app.include_router(evaluation_router)
    app.include_router(evaluation_admin_router)
    app.include_router(evaluation_instruments_router)
    app.include_router(coordinator_router)
    app.include_router(comments_router)
    app.include_router(subject_comments_router)
    app.include_router(subject_comment_admin_router)

    @app.middleware("http")
    async def csrf_protection(request: Request, call_next):
        path = request.url.path
        if path == "/admin" or path.startswith("/admin/") or path in {"/dashboard", "/evaluation"}:
            route_path = next((route.path for route in app.routes
                               if route.matches(request.scope)[0] == Match.FULL), None)
            policy = ROUTE_POLICIES.get((request.method, route_path))
            def resolve_permissions():
                from fastapi import HTTPException
                with SessionLocal() as db:
                    try:
                        user = get_current_user(db, request.cookies.get(SESSION_COOKIE))
                        return grants_for(user)
                    except (HTTPException, ValueError, TypeError):
                        return None
            grants = await run_in_threadpool(resolve_permissions)
            if grants is None:
                return RedirectResponse("/login", status_code=303)
            if not policy_allowed(grants, policy):
                return PlainTextResponse("No tienes permiso para esta operación.", status_code=403)
            request.state.permissions = grants
        # Public evaluation routes are authorized by their short-lived secret token, not an admin session.
        if request.url.path.startswith("/evaluar/s/"):
            return await call_next(request)
        if not await validate_csrf_request(request):
            return PlainTextResponse("No se pudo validar la solicitud. Inténtalo de nuevo.", status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def comments_privacy(request: Request, call_next):
        if request.url.path.rstrip("/") not in {COMMENTS_PATH, SUBJECT_COMMENTS_PATH}:
            return await call_next(request)
        response = await call_next(request)
        response.headers.update(PRIVATE_HEADERS)
        return response

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, db: Session = Depends(get_db)):
        from fastapi import HTTPException
        try:
            user = get_current_user(db, request.cookies.get(SESSION_COOKIE))
        except (HTTPException, ValueError, TypeError):
            user = None
        request.state.permissions = grants_for(user)
        return templates.TemplateResponse(
            "home.html",
            {"request": request, "app_name": settings.app_name, "current_user": user},
        )

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard(
        request: Request,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        dashboard_data = {}
        if allowed(request.state.permissions, "academico.modulo.consultar"):
            active_period = db.scalar(
                select(AcademicPeriod).where(AcademicPeriod.is_active.is_(True)).order_by(AcademicPeriod.id.desc())
            )
            active_period_groups = db.scalars(
                select(PeriodGroup)
                .options(joinedload(PeriodGroup.group).joinedload(Group.career))
                .where(
                    PeriodGroup.period_id == active_period.id,
                    PeriodGroup.is_active.is_(True),
                )
            ).unique().all() if active_period else []
            load_summaries = [summarize_period_group(db, period_group) for period_group in active_period_groups]
            dashboard_data = {
                "period_name": active_period.name if active_period else "Sin periodo activo",
                "period_status": "Periodo configurado" if active_period else "No hay periodo activo",
                "has_active_period": active_period is not None,
                "periods": db.scalar(select(func.count()).select_from(AcademicPeriod)) or 0,
                "careers": db.scalar(
                    select(func.count()).select_from(Career).where(Career.is_active.is_(True))
                ) or 0,
                "groups": db.scalar(
                    select(func.count()).select_from(Group).where(Group.is_active.is_(True))
                ) or 0,
                "period_groups": len(active_period_groups),
                "complete_loads": sum(summary.is_complete for summary in load_summaries),
                "pending_loads": sum(not summary.is_complete for summary in load_summaries),
                "teacher_assignments": sum(summary.assigned_subjects for summary in load_summaries),
                "teachers": db.scalar(
                    select(func.count()).select_from(Teacher).where(Teacher.is_active.is_(True))
                ) or 0,
                "subjects": db.scalar(
                    select(func.count()).select_from(Subject).where(Subject.is_active.is_(True))
                ) or 0,
            }
        if allowed(request.state.permissions, "evaluacion.modulo.consultar"):
            dashboard_data.update({
                "open_campaigns": db.scalar(
                    select(func.count()).select_from(EvaluationCampaign).where(EvaluationCampaign.status == "OPEN")
                ) or 0,
                "sessions_today": db.scalar(
                    select(func.count()).select_from(EvaluationSession).where(
                        func.date(EvaluationSession.created_at) == func.current_date()
                    )
                ) or 0,
                "completed_sessions": db.scalar(
                    select(func.count()).select_from(EvaluationSession).where(
                        func.date(EvaluationSession.completed_at) == func.current_date(),
                        EvaluationSession.status == "COMPLETED",
                    )
                ) or 0,
            })
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "request": request,
                "app_name": settings.app_name,
                "current_user": current_user,
                "dashboard": dashboard_data,
            },
        )

    @app.get("/health")
    def health():
        return {"status": "ok", "app": settings.app_name}

    @app.exception_handler(401)
    def unauthorized(_request: Request, _exc):
        return RedirectResponse(url="/login", status_code=303)

    return app


app = create_app()
