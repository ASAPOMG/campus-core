import base64
import hashlib
import hmac
import os
import time

from app.core.config import settings


PASSWORD_ITERATIONS = 260_000
SESSION_COOKIE = "campus_core_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 8
CSRF_COOKIE = "campus_core_login_csrf"
CSRF_FIELD_NAME = "csrf_token"
CSRF_MAX_AGE_SECONDS = 60 * 60


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode(),
        base64.urlsafe_b64encode(digest).decode(),
    )


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        algorithm, iterations, salt, expected = hashed_password.split("$", 3)
    except ValueError:
        return False

    if algorithm != "pbkdf2_sha256":
        return False

    salt_bytes = base64.urlsafe_b64decode(salt.encode())
    expected_bytes = base64.urlsafe_b64decode(expected.encode())
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, int(iterations))
    return hmac.compare_digest(candidate, expected_bytes)


def create_session_token(user_id: int) -> str:
    expires_at = int(time.time()) + SESSION_MAX_AGE_SECONDS
    payload = f"{user_id}:{expires_at}"
    signature = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest()
    raw_token = payload.encode() + b"." + base64.urlsafe_b64encode(signature)
    return base64.urlsafe_b64encode(raw_token).decode()


def read_session_token(token: str | None) -> int | None:
    if not token:
        return None

    try:
        raw_token = base64.urlsafe_b64decode(token.encode()).decode()
        payload, signature = raw_token.rsplit(".", 1)
        user_id, expires_at = payload.split(":", 1)
    except (ValueError, UnicodeDecodeError):
        return None

    expected = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest()
    signature_bytes = base64.urlsafe_b64decode(signature.encode())
    if not hmac.compare_digest(expected, signature_bytes):
        return None

    if int(expires_at) < int(time.time()):
        return None

    return int(user_id)


def create_session_csrf_token(session_token: str | None) -> str:
    if not session_token:
        return ""

    message = f"csrf:session:{session_token}".encode()
    digest = hmac.new(settings.secret_key.encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode()


def create_login_csrf_token() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def create_public_evaluation_csrf_token(token: str) -> str:
    """Bind anonymous public form writes to the unguessable session capability URL."""
    message = f"csrf:public-evaluation:{token}".encode()
    digest = hmac.new(settings.secret_key.encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode()


def verify_public_evaluation_csrf_token(token: str, submitted_token: str | None) -> bool:
    if not submitted_token:
        return False
    return hmac.compare_digest(create_public_evaluation_csrf_token(token), submitted_token)
