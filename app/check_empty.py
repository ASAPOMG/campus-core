"""Run once between migrations and the first account creation."""
from sqlalchemy import inspect, text

from app.core.database import engine


def check_empty():
    with engine.connect() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        tables = set(inspect(db).get_table_names(schema="public"))
        if 'alembic_version' not in tables or db.execute(
            text("SELECT version_num FROM public.alembic_version")
        ).scalars().all() != ["202611170020"]:
            raise SystemExit("Faltan migraciones o la revisión de esquema no coincide.")
        tables.remove("alembic_version")
        if len(tables) != 38 or "users" not in tables:
            raise SystemExit("El esquema no corresponde a la instalación inicial.")
        quote = db.dialect.identifier_preparer.quote_identifier
        for name in sorted(tables):
            if db.scalar(text(f"SELECT EXISTS (SELECT 1 FROM public.{quote(name)})")):
                raise SystemExit("La base ya contiene registros. No se modificó nada.")
        print(f"Instalación vacía verificada · {len(tables)} tablas sin registros.")


if __name__ == "__main__":
    check_empty()
