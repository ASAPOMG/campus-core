"""EDC-only presentation adapter. No new result arithmetic or database reads."""
from fractions import Fraction

from app.admin.groups import SHIFT_LABELS
from app.evaluation.results_analysis import display_score
from app.evaluation.service import EvaluationError

PAGE_SIZE = 10

SCORE_RANGES = {
    "lt7": (None, Fraction(7), False),
    "7_8": (Fraction(7), Fraction(8), False),
    "8_9": (Fraction(8), Fraction(9), False),
    "9_10": (Fraction(9), Fraction(10), True),
}


def _ranking_version(report, teachers):
    requested = report["filters"].get("version_id")
    versions = {panel["id"] for teacher in teachers for panel in teacher["panels"]
                if panel["selection"] is not None and (requested is None or panel["id"] == requested)}
    if not versions:
        if any(panel["blocks"] and not panel["comparable"]
               for teacher in teachers for panel in teacher["panels"]
               if requested is None or panel["id"] == requested):
            raise EvaluationError(["Esta selección contiene escalas incompatibles; no se puede crear un ranking combinado."])
        return None
    if len(versions) != 1:
        raise EvaluationError(["Para comparar calificaciones, selecciona una sola versión de instrumento; las versiones no se mezclan."])
    version_id = next(iter(versions))
    scales = {q["scale_id"] for q in report["questions"] if q["version_id"] == version_id}
    if len(scales) != 1:
        raise EvaluationError(["Esta versión contiene escalas incompatibles; no se puede crear un ranking combinado."])
    return version_id


def filter_order_teachers(report, *, score_range="all", order="name"):
    """Select and sort teachers before pagination using exact, comparable values."""
    teachers = [teacher for teacher in report["teachers"] if teacher["selected_assignments"]]
    score_requested = score_range != "all" or order != "name"
    version_id = _ranking_version(report, teachers) if score_requested else None
    scores = {}
    for teacher in teachers:
        panel = next((p for p in teacher["panels"] if p["id"] == version_id), None) if version_id else None
        scores[teacher["id"]] = (panel["selection"] if panel and panel["comparable"] else None)

    if score_range != "all":
        lower, upper, inclusive_upper = SCORE_RANGES[score_range]
        teachers = [t for t in teachers if scores[t["id"]] is not None
                    and (lower is None or scores[t["id"]] >= lower)
                    and (scores[t["id"]] <= upper if inclusive_upper else scores[t["id"]] < upper)]

    if order == "name":
        teachers.sort(key=lambda t: (t["name"].casefold(), t["id"]))
    else:
        direction = -1 if order == "score_desc" else 1
        teachers.sort(key=lambda t: (scores[t["id"]] is None,
                                    direction * scores[t["id"]] if scores[t["id"]] is not None else 0,
                                    t["name"].casefold(), t["id"]))

    report["teachers"] = teachers
    report["view_filters"] = {"score_range": score_range, "order": order,
                              "ranking_version_id": version_id}
    report["score_context"] = score_context(report)
    report["active_filter_labels"] = active_filter_labels(report, score_range, order)
    report["ranking_unavailable"] = bool(score_requested and version_id is None)
    report["teacher_count"] = len(teachers)
    return teachers


def score_context(report):
    filters = report["filters"]
    parts = []
    if filters.get("career_id"):
        parts.append(next(c["name"] for c in report["careers"] if c["id"] == filters["career_id"]))
    if filters.get("shift"):
        parts.append(SHIFT_LABELS[filters["shift"]].removeprefix("Turno "))
    if filters.get("period_group_id"):
        parts.append(next(g["code"] for g in report["groups"] if g["id"] == filters["period_group_id"]))
    if filters.get("subject_id"):
        parts.append(next(s["name"] for s in report["subjects"] if s["id"] == filters["subject_id"]))
    return "Promedio — " + " · ".join(parts) if parts else "Promedio general"


def active_filter_labels(report, score_range, order):
    filters = report["filters"]
    labels = []
    for key, collection, field in (("career_id", "careers", "name"), ("period_group_id", "groups", "code"),
                                   ("subject_id", "subjects", "name"), ("version_id", "versions", "instrument")):
        if filters.get(key):
            labels.append(next(row[field] for row in report[collection] if row["id"] == filters[key]))
    if filters.get("shift"):
        labels.append(SHIFT_LABELS[filters["shift"]])
    if score_range != "all":
        labels.append("Rango de calificación")
    if order != "name":
        labels.append("Mayor a menor" if order == "score_desc" else "Menor a mayor")
    return labels


def point(value, domain):
    if value is None or domain is None:
        return None
    low, high = domain
    if not low <= value <= high:
        return None
    if low == high:
        return 5000
    return int((Fraction(value) - low) * 10000 / (high - low))


def presentation_row(identifier, label, value, n, domain, *, scope, state=None, unit="asignaciones comparables"):
    position = point(value, domain)
    if value is not None and position is None:
        state = "Fuera del rango declarado" if domain else "Rango no determinable"
    return dict(id=identifier, label=label, value=value, formatted=display_score(value) if value is not None else "Sin resultados",
                n=n, position=position, scope=scope, unit=unit,
                state=state or ("Con resultado" if value is not None else "Sin respuestas numéricas"))


def charts(report, entities, kind):
    panels = []
    for version in report["versions"]:
        if report["filters"]["version_id"] and version["id"] != report["filters"]["version_id"]:
            continue
        questions = [q for q in report["questions"] if q["version_id"] == version["id"]]
        scales = {q["scale_id"]: q["scale"] for q in questions}
        for scale_id, name in sorted(scales.items()):
            values = [o["numeric_value"] for o in report["options"] if o["scale_id"] == scale_id and o["numeric_value"] is not None]
            domain = (min(values), max(values)) if values else None
            rows = []
            for entity in entities:
                panels_for_entity = entity["panels"] if kind == "teacher" else entity["versions"]
                panel = next((p for p in panels_for_entity if p["id"] == version["id"]), None)
                if panel is None:
                    continue
                if kind == "teacher":
                    for key, caption in [("global", "Global del periodo"), ("selection", "Selección")]:
                        if key == "selection" and not report["filtered"]:
                            continue
                        rows.append(presentation_row(entity["id"], entity["name"], panel[key], panel[key + "_n"], domain,
                            scope=caption, state="Escalas incompatibles" if len(scales) != 1 else None))
                elif kind == "assignment":
                    rows.append(presentation_row(entity["id"], entity["group"] + " · " + entity["subject"],
                        panel["grade"]["value"], panel["grade"]["valid"], domain, scope="Preguntas con resultado",
                        state="Escalas incompatibles" if not panel["grade"]["comparable"] else None, unit="preguntas con resultado"))
                else:
                    for q in panel["questions"]:
                        if q["scale_id"] == scale_id:
                            rows.append(presentation_row(q["id"], q["text"], q["average"], q["n"], domain, scope="Respuestas numéricas", unit="respuestas numéricas"))
            if rows:
                panels.append(dict(version=version, scale=name, scale_id=scale_id, domain=domain, rows=rows))
    return panels


def indicators(report, teachers, *, include_unassigned=False):
    ids = {t["id"] for t in teachers}
    assignments = [a for a in report["assignments"] if a["selected"] and (
        a["teacher_id"] in ids or (include_unassigned and a["teacher_id"] is None))]
    version = report["filters"]["version_id"]
    panels = [(a, [p for p in a["versions"] if not version or p["id"] == version]) for a in assignments]
    numeric = sum(any(p["numeric_answers"] for p in pp) for _, pp in panels)
    return dict(teachers=len(ids), assignments=len(assignments), numeric=numeric, without_numeric=len(assignments)-numeric,
        comparable=sum(any(p["grade"]["value"] is not None for p in pp) for _, pp in panels),
        unversioned=sum(not a["versions"] for a in assignments),
        blocks=sum(p["blocks"] for _, pp in panels for p in pp),
        answers=sum(p["numeric_answers"] for _, pp in panels for p in pp),
        sessions=sum(c["n"] for c in report["session_cohorts"] if (not version or c["version_id"] == version)
                     and (ids.intersection(c["teachers"] or []) or (include_unassigned and None in (c["teachers"] or [])))))


def paginate(report, page):
    teachers = [t for t in report["teachers"] if t["selected_assignments"]]
    pages = max(1, (len(teachers) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    visible = teachers[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    report.update(teacher_count=len(teachers), teacher_page=visible, pages=pages, page=page,
        first=(page - 1) * PAGE_SIZE + 1 if teachers else 0, last=min(page * PAGE_SIZE, len(teachers)),
        selection_totals=indicators(report, teachers, include_unassigned=True), page_totals=indicators(report, visible))
    return page


def capture_states(report, assignment):
    states = set()
    for row in report["capture"]:
        if row["assignment_id"] != assignment["id"]:
            continue
        if report["filters"]["version_id"] and row["version_id"] != report["filters"]["version_id"]:
            continue
        if row["status"] in {"PREPARED", "IN_PROGRESS"}:
            states.add("Pendiente vencido; resolución contextual" if row["stale"] else (
                "Bloque completo; sesión pendiente de finalizar" if row["finished"] else "Bloque pendiente de captura"))
        elif row["status"] in {"CANCELLED", "EXPIRED"}:
            states.add("Captura cancelada o expirada")
    return sorted(states) or (["Sin versión capturada"] if not assignment["versions"] else [])


def _career_series(report, rows, career_id):
    """Reuse comparable assignment grades, with one weight per assignment."""
    series = []
    for panel in charts(report, rows, "assignment"):
        values = [row["value"] for row in panel["rows"] if row["value"] is not None]
        incompatible = any(row["state"] == "Escalas incompatibles" for row in panel["rows"])
        value = sum(values, Fraction()) / len(values) if values else None
        valid_ids = {row["id"] for row in panel["rows"] if row["value"] is not None}
        score = presentation_row(career_id, rows[0]["career"], value, len(values), panel["domain"],
            scope="Carrera en esta selección", state="Escalas incompatibles" if incompatible else None)
        series.append({**panel, "score": score, "evaluated_groups": len({
            row["period_group_id"] for row in rows if row["id"] in valid_ids})})
    return series


def career_scores(report, assignments):
    """Keep career totals and split the same assignments by catalogued shift."""
    careers = {}
    for assignment in assignments:
        careers.setdefault(assignment["career_id"], []).append(assignment)
    result = []
    for career_id, rows in sorted(careers.items(), key=lambda item: (item[1][0]["career"], item[0])):
        turns = []
        for shift in [*SHIFT_LABELS, None]:
            members = [row for row in rows if (row.get("shift") if row.get("shift") in SHIFT_LABELS else None) == shift]
            if not members:
                continue
            turns.append(dict(code=shift, label=SHIFT_LABELS.get(shift, "Turno pendiente de validar"),
                group_count=len({row["period_group_id"] for row in members}),
                series=_career_series(report, members, career_id) if shift else []))
        result.append(dict(id=career_id, name=rows[0]["career"], series=_career_series(report, rows, career_id), turns=turns,
            group_count=len({row["period_group_id"] for row in rows})))
    return result


def teacher_cards(report, teachers=None):
    """Re-present exact results without merging versions or rescaling grades."""
    cards = []
    for teacher in report["teachers"] if teachers is None else teachers:
        if not teacher["selected_assignments"]:
            continue
        series = []
        for panel in charts(report, [teacher], "teacher"):
            global_row = next(r for r in panel["rows"] if r["scope"] == "Global del periodo")
            selected_row = next((r for r in panel["rows"] if r["scope"] == "Selección"), global_row)
            series.append({**panel, "global_row": global_row, "selected_row": selected_row,
                "headline": selected_row if report["filtered"] else global_row})
        assignments = teacher["selected_assignments"]
        cards.append({**teacher, "initials": "".join(word[0] for word in teacher["name"].split()[:2]),
            "career_scores": career_scores(report, assignments),
            "series": series, "assignment_charts": charts(report, assignments, "assignment"),
            "careers": sorted({a["career"] for a in assignments}),
            "group_count": len({a["period_group_id"] for a in assignments}),
            "subject_count": len({a["subject_id"] for a in assignments})})
    return cards
