from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.core.config import settings
from app.core.security import SESSION_COOKIE, create_session_csrf_token
from app.core.permissions import allowed, policy_allowed, policy_for_url


def csrf_template_context(request: Request) -> dict:
    grants = getattr(request.state, "permissions", frozenset())
    return {"csrf_token": create_session_csrf_token(request.cookies.get(SESSION_COOKIE)),
            "can": lambda p: allowed(grants, p),
            "can_route": lambda method, url: policy_allowed(grants, policy_for_url(method, url)),
            "can_edit_assignments": any(allowed(grants, "academico.asignaciones."+action)
                for action in ("cambiar_identidad", "ajustar_horas", "activar", "desactivar"))}


templates = Jinja2Templates(
    directory="app/templates",
    context_processors=[csrf_template_context],
)


templates.env.globals.update(
    institution_name=settings.institution_name,
    campus_timezone=settings.campus_timezone,
    campus_mark=settings.app_name[:2].upper(),
    app_name=settings.app_name,
)
