from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth.service import authenticate_user
from app.core.permissions import grants_for, policy_allowed, ROUTE_POLICIES
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    CSRF_COOKIE,
    CSRF_MAX_AGE_SECONDS,
    SESSION_COOKIE,
    SESSION_MAX_AGE_SECONDS,
    create_login_csrf_token,
    create_session_token,
)
from app.core.templates import templates

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    login_csrf_token = request.cookies.get(CSRF_COOKIE) or create_login_csrf_token()
    response = templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "app_name": settings.app_name,
            "error": None,
            "login_csrf_token": login_csrf_token,
        },
    )
    if not request.cookies.get(CSRF_COOKIE):
        response.set_cookie(
            CSRF_COOKIE,
            login_csrf_token,
            max_age=CSRF_MAX_AGE_SECONDS,
            httponly=True,
            samesite="lax",
        )
    return response


@router.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = authenticate_user(db, email, password)
    if user is None:
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "app_name": settings.app_name,
                "error": "Correo o contrasena incorrectos.",
                "login_csrf_token": request.cookies.get(CSRF_COOKIE, ""),
            },
            status_code=400,
        )

    destination = "/dashboard" if policy_allowed(grants_for(user), ROUTE_POLICIES[("GET", "/dashboard")]) else "/"
    response = RedirectResponse(url=destination, status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(user.id),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(CSRF_COOKIE)
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response
