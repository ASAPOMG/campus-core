"""Integration tests. Only run against the empty, disposable test database."""
import os
import re
import secrets
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from fastapi.testclient import TestClient
from app.accounts import create_account
from app.check_empty import check_empty
from app.main import app
from app.core.database import engine
from app.core.config import settings
from configure import generate


class Configuration(unittest.TestCase):
    def test_fresh_secrets_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            generate(path)
            original = path.read_bytes()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                generate(path)
            self.assertEqual(original, path.read_bytes())
            other = Path(d) / ".env2"
            generate(other)
            self.assertNotEqual(original, other.read_bytes())


class Installation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if (os.getenv("CAMPUS_TEST") != "disposable"
                or urlsplit(settings.database_url).path != "/campus_test"):
            raise RuntimeError("Usa exclusivamente la base temporal campus_test.")
        cls.addClassCleanup(engine.dispose)
        check_empty()
        cls.password = secrets.token_urlsafe(24)
        for role in ("admin", "evaluacion_resultados_consulta"):
            create_account(role + "@example.invalid", "Test", cls.password, role)

    def setUp(self):
        self.client = TestClient(app, follow_redirects=False)
        self.addCleanup(self.client.close)

    def login(self, role="admin"):
        form = self.client.get("/login")
        token = re.search(r'name="csrf_token" value="([^"]+)"', form.text).group(1)
        r = self.client.post("/login", data={"csrf_token": token,
            "email": role + "@example.invalid", "password": self.password})
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["location"], "/dashboard")

    def test_admin_empty_pages(self):
        self.login()
        for path in ["/dashboard", "/admin", "/evaluation", "/admin/evaluaciones/convocatorias",
                     "/admin/evaluaciones/instrumentos", "/admin/evaluaciones/sesiones",
                     "/admin/periodos", "/admin/carreras", "/admin/grupos",
                     "/admin/grupos-periodo", "/admin/docentes", "/admin/materias",
                     "/admin/planes-estudio", "/admin/carga-academica"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertIn("Aún no hay registros académicos", self.client.get("/dashboard").text)

    def test_grants(self):
        self.login()
        self.assertEqual(self.client.get("/admin/evaluaciones/resultados").status_code, 403)

    def test_reader(self):
        self.login("evaluacion_resultados_consulta")
        self.assertEqual(self.client.get("/admin/evaluaciones/resultados").status_code, 200)
        self.assertEqual(self.client.get("/admin/docentes").status_code, 403)

    def test_anonymous_redirect(self):
        self.assertEqual(self.client.get("/dashboard").headers["location"], "/login")

    def test_csrf(self):
        self.assertEqual(self.client.post("/login", data={}).status_code, 403)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            create_account("ADMIN@example.invalid", "Test", self.password, "evaluacion_admin")
        self.login()

    def test_nonempty_database_rejected(self):
        with self.assertRaises(SystemExit):
            check_empty()
