# Campus Core

**Gestión académica y evaluación docente para universidades** · Python 3.12 · FastAPI · SQLAlchemy · PostgreSQL 16 · Alembic · Jinja2

Campus Core organiza la oferta académica por periodo y vincula cada evaluación con el grupo, la materia y el docente correspondientes. La instalación comienza con una base vacía. Cada universidad define sus catálogos, personas, instrumentos y convocatorias.

![Panel de Campus Core al iniciar una universidad sin datos](docs/dashboard.png)

## Qué se puede hacer

| Módulo | Funcionalidad |
| --- | --- |
| Gestión académica | Periodos, carreras, planes de estudio, materias, grupos y docentes. |
| Carga académica | Vinculación de grupos con periodos y asignación de docentes por materia. |
| Evaluación docente | Instrumentos con versiones, convocatorias, sesiones y captura de respuestas. |
| Análisis | Resultados agregados, filtros, desglose por docente, grupo y asignatura, impresión y CSV. |
| Permisos | Acceso por rol, rutas administrativas con autorización explícita y formularios con protección CSRF. |

## Primer arranque local

Necesitas Python 3.12, Docker Engine con Compose v2 o Docker Desktop. Ejecuta los comandos desde la raíz del proyecto en una carpeta nueva. En Windows puedes usar `py -3.12` en lugar de `python3`.

1. Genera una configuración exclusiva para la instalación.

   ```sh
   python3 configure.py
   ```

   El archivo local `.env` contiene las claves generadas. Personaliza `APP_NAME`, `INSTITUTION_NAME`, `CAMPUS_TIMEZONE` y, si hace falta, `WEB_PORT`. Usa una zona IANA como `America/Mexico_City`. Guarda el archivo de forma privada y conserva el nombre de proyecto generado para reutilizar el mismo volumen.

2. Levanta los servicios y comprueba que la base está vacía.

   ```sh
   docker compose up -d --build --wait
   docker compose exec web python -m app.check_empty
   ```

   La comprobación exige la última revisión de Alembic y 38 tablas de aplicación vacías. Ejecútala antes de crear cuentas. Si detecta registros, revisa el volumen seleccionado. El comando no borra datos.

3. Crea una cuenta administradora. El comando pide el correo, el nombre y una contraseña privada de 14 caracteres como mínimo. El sistema no trae usuarios ni contraseñas universales.

   ```sh
   docker compose exec web python -m app.accounts admin
   ```

4. Abre [Campus Core](http://127.0.0.1:18080/login) en el equipo anfitrión. Adecúa el puerto si lo cambiaste. Para dar acceso a resultados, crea otra cuenta con su propio correo y el rol de consulta.

   ```sh
   docker compose exec web python -m app.accounts evaluacion_resultados_consulta
   ```

   La administración académica y la consulta de resultados tienen permisos separados. Para ver los demás roles disponibles usa `docker compose exec web python -m app.accounts --help`.

5. Cuando termines, usa `docker compose down`. Para volver, ejecuta `docker compose up -d --wait` desde la misma carpeta. El volumen persiste. Evita la opción `-v` si quieres conservarlo.

## Configurar la primera evaluación

1. En **Catálogos académicos**, registra periodo, carreras, materias, planes, grupos y docentes.
2. Vincula los grupos con el periodo. En **Carga académica**, asigna cada materia y docente.
3. En **Instrumentos**, define las preguntas y publica una versión.
4. Crea la convocatoria para el periodo y configura sus fechas. Revisa las asignaciones antes de abrirla.
5. Prepara una sesión de prueba local. Usa la cuenta de consulta para revisar los agregados de la campaña.

## Decisiones de diseño

- **Trazabilidad.** Una asignación ya evaluada conserva su identidad histórica. Las operaciones académicas y el inicio de sesiones coordinan sus transacciones en PostgreSQL.
- **Cálculo.** Cada pregunta usa las respuestas numéricas válidas. La nota de una asignación promedia sus preguntas comparables y la nota global promedia las asignaciones evaluadas con el mismo peso. Una asignación sin respuestas válidas queda fuera del promedio.
- **Aislamiento.** Cada instalación usa su propio volumen y claves. Solo la web publica un puerto en la interfaz local. PostgreSQL se comunica por una red privada de Compose.
- **Portabilidad.** Aplicación web en un monolito modular. La administración, autenticación y evaluación comparten base de datos y se distribuyen en una sola imagen de aplicación.

## Recorrido por el código

| Ruta | Qué revisar |
| --- | --- |
| [app/main.py](app/main.py) | Registro de rutas, sesión y controles de acceso |
| [app/core/permissions.py](app/core/permissions.py) | Correspondencia entre operaciones y roles |
| [app/admin](app/admin) | Catálogos y reglas académicas |
| [app/evaluation](app/evaluation) | Ciclo de evaluación y resultados |
| [alembic/versions](alembic/versions) | Evolución del esquema en 21 migraciones |
| [tests](tests) | Pruebas de instalación y acceso |

## Alcance y operación

Esta versión de desarrollo está pensada para revisión e instalación local en una base nueva. No contiene cargas académicas, evaluaciones, respaldos ni historial de otra universidad. La captura común por matrícula y la consulta privada de comentarios requieren configuración y autorización adicionales y están deshabilitadas de forma predeterminada.

Antes de usar datos reales, revisa con la universidad los permisos, el aviso de privacidad, los plazos de conservación, el manejo de secretos y la restauración de respaldos. Para dar acceso a otros equipos se necesita diseñar y validar la publicación con HTTPS, cookies seguras y controles de red. Mantén la configuración local para las pruebas.

Consulta las [pruebas de instalación](tests/README.md) para reproducir la validación en una base desechable.
