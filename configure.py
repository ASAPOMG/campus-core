"""Generate local settings once, using only Python's standard library."""
import os
from pathlib import Path
import secrets


def generate(path):
    lines = [
        "COMPOSE_PROJECT_NAME=campus-" + secrets.token_hex(6),
        "APP_NAME='Campus Core'",
        "INSTITUTION_NAME='Mi universidad'",
        "CAMPUS_TIMEZONE=America/Mexico_City",
        "WEB_PORT=18080",
        "APP_SECRET_KEY=" + secrets.token_hex(32),
        "DB_OWNER_PASSWORD=" + secrets.token_hex(32),
        "CAMPUS_DB_PASSWORD=" + secrets.token_hex(32),
    ]
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    try:
        generate(Path(__file__).with_name(".env"))
    except FileExistsError:
        raise SystemExit("Ya existe .env. Se conserva la configuración original.")
    print("Configuración creada. Personaliza APP_NAME e INSTITUTION_NAME en .env.")
