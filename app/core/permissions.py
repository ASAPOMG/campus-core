"""Explicit institutional grants. Unknown roles, actions and scopes fail closed."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    permissions: tuple[str, ...]
    any_of: bool = False
    scope: str = "institucional"


ROUTE_POLICIES: dict[tuple[str, str], Policy] = {}


def register(method, path, *permissions, any_of=False):
    ROUTE_POLICIES[(method, path)] = Policy(tuple(permissions), any_of)


CATALOGS = {
    "periodos": ("period_id", "nuevo"), "carreras": ("career_id", "nueva"),
    "grupos": ("group_id", "nuevo"), "grupos-periodo": ("period_group_id", "nuevo"),
    "docentes": ("teacher_id", "nuevo"), "materias": ("subject_id", "nueva"),
}
for resource, (identifier, form) in CATALOGS.items():
    base = f"/admin/{resource}"
    permission = f"academico.{resource}"
    register("GET", base, permission + ".consultar")
    register("GET", base + "/" + form, permission + ".consultar", permission + ".crear")
    register("POST", base, permission + ".crear")
    register("GET", base + "/{" + identifier + "}/editar", permission + ".consultar", permission + ".actualizar")
    register("POST", base + "/{" + identifier + "}", permission + ".actualizar")
    for action in ("activar", "desactivar"):
        register("POST", base + "/{" + identifier + "}/" + action, permission + "." + action)

register("GET", "/admin", *(f"academico.{r}.consultar" for r in CATALOGS), any_of=True)
register("GET", "/dashboard", "academico.modulo.consultar", "evaluacion.modulo.consultar", any_of=True)
register("GET", "/evaluation", "evaluacion.modulo.consultar")
for path in ("/admin/planes-estudio", "/admin/planes-estudio/{career_id}"):
    register("GET", path, "academico.planes.consultar")
for suffix, action in (("", "crear"), ("/materias", "agregar_materia"),
                       ("/materias/{assignment_id}/nivel", "mover_materia"),
                       ("/materias/{assignment_id}/quitar", "quitar_materia")):
    register("POST", "/admin/planes-estudio/{career_id}" + suffix, "academico.planes." + action)
for path in ("/admin/carga-academica", "/admin/carga-academica/{period_group_id}"):
    register("GET", path, "academico.asignaciones.consultar")
register("POST", "/admin/carga-academica/{period_group_id}/preparar", "academico.asignaciones.preparar")
register("POST", "/admin/carga-academica/{period_group_id}/asignaciones/{assignment_id}",
         *("academico.asignaciones." + a for a in ("cambiar_identidad", "ajustar_horas", "activar", "desactivar")), any_of=True)

B = "/admin/evaluaciones"
register("GET", B + "/resultados", "evaluacion.resultados.consultar")
for path in ("/resultados/docentes", "/resultados/docentes/{teacher_id}", "/resultados/asignaciones/{assignment_id}"):
    register("GET", B + path, "evaluacion.resultados.consultar")
register("GET", B + "/resultados/reporte-imprimible", "evaluacion.resultados.consultar")
register("GET", B + "/resultados/reporte-descarga", "evaluacion.resultados.consultar")
for path, action in (("/convocatorias", "consultar"), ("/convocatorias/nueva", "crear"),
                      ("/convocatorias/{campaign_id}/editar", "actualizar")):
    permissions = ["evaluacion.campanas.consultar"]
    if action != "consultar":
        permissions.append("evaluacion.campanas." + action)
    register("GET", B + path, *permissions)
for path, action in (("/convocatorias", "crear"), ("/convocatorias/{campaign_id}", "actualizar"),
                      ("/convocatorias/{campaign_id}/abrir", "abrir"), ("/convocatorias/{campaign_id}/cerrar", "cerrar")):
    register("POST", B + path, "evaluacion.campanas." + action)
# Session operational data/capture capability is not part of evaluation consultation.
register("GET", B + "/sesiones", "evaluacion.sesiones.operar")
register("POST", B + "/sesiones/preparar", "evaluacion.sesiones.operar", "evaluacion.sesiones.preparar")
register("POST", B + "/sesiones/{session_id}/cancelar", "evaluacion.sesiones.operar", "evaluacion.sesiones.cancelar")
for path in ("/instrumentos", "/instrumentos/{instrument_id}", "/versiones/{version_id}", "/versiones/{version_id}/previsualizar"):
    register("GET", B + path, "evaluacion.instrumentos.consultar")
register("GET", B + "/instrumentos/nuevo", "evaluacion.instrumentos.consultar", "evaluacion.instrumentos.crear")
register("GET", B + "/versiones/{version_id}/editar", "evaluacion.instrumentos.consultar", "evaluacion.instrumentos.editar_borrador")
register("POST", B + "/instrumentos", "evaluacion.instrumentos.crear")
register("POST", B + "/instrumentos/{instrument_id}/versiones", "evaluacion.instrumentos.crear_version")
for suffix in ("dimensiones", "dimensiones/{dimension_id}", "escalas", "escalas/{scale_id}",
               "escalas/{scale_id}/opciones", "opciones/{option_id}", "preguntas", "preguntas/{question_id}"):
    register("POST", B + "/versiones/{version_id}/" + suffix, "evaluacion.instrumentos.editar_borrador")
register("POST", B + "/versiones/{version_id}/publicar", "evaluacion.instrumentos.publicar")

academic = frozenset({"academico.modulo.consultar"}
    | {f"academico.{r}.{a}" for r in CATALOGS for a in ("consultar","crear","actualizar","activar","desactivar")}
    | {f"academico.planes.{a}" for a in ("consultar","crear","agregar_materia","mover_materia","quitar_materia")}
    | {f"academico.asignaciones.{a}" for a in ("consultar","preparar","cambiar_identidad","ajustar_horas","activar","desactivar","eliminar")})
evaluation = frozenset({"evaluacion.modulo.consultar"}
    | {f"evaluacion.campanas.{a}" for a in ("consultar","crear","actualizar","abrir","cerrar")}
    | {f"evaluacion.sesiones.{a}" for a in ("operar","preparar","cancelar")}
    | {f"evaluacion.instrumentos.{a}" for a in ("consultar","crear","crear_version","editar_borrador","publicar")})
results = frozenset({"evaluacion.resultados.consultar"})
coordination = frozenset({"evaluacion.coordinacion.administrar", "evaluacion.coordinacion.resultados.consultar"})
PERMISSIONS = academic | evaluation | results | coordination | {"evaluacion.comentarios.consultar"}
ROLE_GRANTS = {
    "admin": academic | evaluation,
    "academico_admin": academic,
    "academico_consulta": frozenset(p for p in academic if p.endswith(".consultar")),
    "evaluacion_admin": evaluation,
    "evaluacion_consulta": frozenset(p for p in evaluation if p.endswith(".consultar")),
    "evaluacion_resultados_consulta": frozenset({"evaluacion.modulo.consultar"}) | results,
    "evaluacion_demo_admin": evaluation | results,
    "evaluacion_coordinacion_admin": frozenset({"evaluacion.modulo.consultar", "evaluacion.coordinacion.administrar"}),
    "evaluacion_coordinacion_consulta": frozenset({"evaluacion.modulo.consultar", "evaluacion.coordinacion.resultados.consultar"}),
    "evaluacion_comentarios_consulta": frozenset({"evaluacion.modulo.consultar", "evaluacion.comentarios.consultar"}),
    "evaluacion_resultados_integrales": frozenset({"evaluacion.modulo.consultar", "evaluacion.resultados.consultar", "evaluacion.coordinacion.resultados.consultar", "evaluacion.comentarios.consultar"}),
    "sin_acceso": frozenset(),
}
# The dedicated reader additionally requires an explicit account/campaign binding.


def grants_for(user):
    return ROLE_GRANTS.get(user.role, frozenset()) if user is not None and user.is_active else frozenset()


def allowed(grants, permission, scope="institucional"):
    return scope == "institucional" and permission in PERMISSIONS and permission in grants


def policy_allowed(grants, policy):
    if policy is None or not policy.permissions:
        return False
    checks = (allowed(grants, p, policy.scope) for p in policy.permissions)
    return any(checks) if policy.any_of else all(checks)


def policy_for_url(method, url):
    path = url.split("?", 1)[0]
    for (verb, route), policy in sorted(ROUTE_POLICIES.items(), key=lambda item: item[0][1].count("{")):
        if verb == method.upper() and re.fullmatch(re.sub(r"\{[^}]+\}", r"[^/]+", route), path):
            return policy
    return None


def require_grants(grants, *permissions):
    from fastapi import HTTPException
    if not all(allowed(grants, p) for p in permissions):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
