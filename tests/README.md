# Pruebas de instalación

Las pruebas crean dos cuentas temporales con contraseñas aleatorias en una base **exclusiva de laboratorio**. Esta base debe llamarse `campus_test`, tener el esquema recién migrado y estar vacía. La aplicación de la universidad queda fuera de esta prueba.

Usa Python 3.12 y un servidor PostgreSQL 16 de laboratorio. Con una cuenta local que pueda crear bases, crea una base nueva cuyo propietario sea el usuario de prueba. Los comandos siguientes suponen autenticación local de PostgreSQL ya configurada por el operador.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt httpx==0.28.1
createdb campus_test
export DATABASE_URL='postgresql+psycopg:///campus_test'
export APP_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export CAMPUS_TEST=disposable
alembic upgrade head
python -m app.check_empty
python -m unittest discover -s tests -v
```

Si el servidor requiere autenticación TCP, configura la URL del entorno de laboratorio en privado. Comprueba que `createdb` tenga éxito antes de continuar. Cada ejecución requiere su propia base recién creada.

La suite comprueba que la configuración no se sobrescribe, que las páginas administrativas se abren sin registros, que el inicio de sesión requiere CSRF y que las cuentas de administración y resultados tienen permisos distintos. También comprueba la redirección anónima, el rechazo de cuentas repetidas y la detección de una base ya usada.

Este conjunto no cubre el ciclo completo de captura, los reportes con respuestas, el rendimiento bajo carga ni el despliegue de producción.
