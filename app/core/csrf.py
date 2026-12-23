import hmac

from fastapi import Request

from app.core.security import (
    CSRF_COOKIE,
    CSRF_FIELD_NAME,
    SESSION_COOKIE,
    create_session_csrf_token,
)


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_ERROR_MESSAGE = "No se pudo validar la solicitud. Inténtalo de nuevo."


async def validate_csrf_request(request: Request) -> bool:
    if request.method not in UNSAFE_METHODS:
        return True

    # Cache the body so FastAPI can parse the same form again in the endpoint.
    await request.body()
    form = await request.form()
    submitted_token = str(form.get(CSRF_FIELD_NAME, ""))
    session_token = request.cookies.get(SESSION_COOKIE)
    expected_token = create_session_csrf_token(session_token)

    if not expected_token:
        expected_token = request.cookies.get(CSRF_COOKIE, "")

    if not submitted_token or not expected_token or not hmac.compare_digest(submitted_token, expected_token):
        return False

    return True
