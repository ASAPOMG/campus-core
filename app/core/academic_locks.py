"""Academic gate precedes all row/table locks; held until commit/rollback."""
from functools import wraps
from inspect import signature

from sqlalchemy import text

ACADEMIC_GATE = 202610130002


def academic_gate(db, *, shared=False):
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    # Reacquiring is intentional: never cache a gate across transaction boundaries.
    db.execute(text(f"SELECT {function}(:key)"), {"key": ACADEMIC_GATE})


def academic_write(function, *, rollback_on_error=True):
    """Wrap routes and maintenance entries before they load mutable context."""
    sig = signature(function)
    @wraps(function)
    def wrapped(*args, **kwargs):
        values = sig.bind(*args, **kwargs).arguments
        db = values["db"]
        academic_gate(db)
        try:
            # Refresh loaded objects after waiting for the gate. No pending writes
            # are flushed here (SessionLocal has autoflush=False).
            for item in list(db.identity_map.values()):
                if item not in db.dirty and item not in db.new:
                    db.expire(item)
            request = values.get("request")
            if request is not None and request.url.path.startswith("/admin/"):
                from app.core.permissions import CATALOGS, require_grants
                from app.admin.models import AcademicPeriod, Career, Group, PeriodGroup, Teacher, Subject
                models = dict(zip(CATALOGS, (AcademicPeriod, Career, Group, PeriodGroup, Teacher, Subject)))
                resource = request.url.path.split("/")[2]
                if resource in CATALOGS and "is_active" in values:
                    identifier = CATALOGS[resource][0]
                    current = db.get(models[resource], values[identifier]) if identifier in values else None
                    if current is None or current.is_active != values["is_active"]:
                        if current is not None or values["is_active"]:
                            action = "activar" if values["is_active"] else "desactivar"
                            require_grants(request.state.permissions, f"academico.{resource}.{action}")
            return function(*args, **kwargs)
        except Exception:
            if rollback_on_error:
                db.rollback()
            raise
    return wrapped


def academic_service(function):
    # Domain services validate/flush; only their transaction owner rolls back.
    return academic_write(function, rollback_on_error=False)
