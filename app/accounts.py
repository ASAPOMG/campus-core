"""Create accounts explicitly from a trusted console. Existing accounts are immutable here."""
import argparse
import getpass
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth.models import User
from app.core.database import SessionLocal
from app.core.permissions import ROLE_GRANTS
from app.core.security import hash_password

ROLES = sorted(set(ROLE_GRANTS) - {"evaluacion_demo_admin", "sin_acceso"})


def create_account(email, name, password, role):
    name, email = name.strip(), email.strip().lower()
    if role not in ROLES or not (1 <= len(name) <= 160):
        raise ValueError("Nombre o rol inválido.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 255:
        raise ValueError("Correo inválido.")
    if len(password.strip()) < 14:
        raise ValueError("Usa una contraseña de al menos 14 caracteres.")
    try:
        with SessionLocal.begin() as db:
            if db.scalar(select(User.id).where(User.email == email)) is not None:
                raise ValueError("El correo ya existe. Se conservó la cuenta original.")
            db.add(User(email=email, full_name=name, role=role, hashed_password=hash_password(password)))
    except IntegrityError:
        raise ValueError("No se pudo crear la cuenta. Comprueba el correo.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=ROLES)
    args = parser.parse_args()
    email = input("Correo institucional: ")
    name = input("Nombre completo: ")
    password = getpass.getpass("Contraseña (14 caracteres como mínimo): ")
    if password != getpass.getpass("Repite la contraseña: "):
        raise SystemExit("Las contraseñas no coinciden.")
    try:
        create_account(email, name, password, args.role)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("Cuenta creada.")


if __name__ == "__main__":
    main()
