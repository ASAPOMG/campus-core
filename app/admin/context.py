from app.auth.models import User
from app.core.config import settings


def admin_context(request, current_user: User, **context):
    return {
        "request": request,
        "app_name": settings.app_name,
        "current_user": current_user,
        **context,
    }
