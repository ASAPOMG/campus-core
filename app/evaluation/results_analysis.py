"""Read-only hierarchical results from one PostgreSQL statement snapshot."""
from collections import defaultdict
from fractions import Fraction

from fastapi import HTTPException
from sqlalchemy import Integer, and_, case, cast, func, literal, select
from sqlalchemy.dialects.postgresql import JSONB

from app.admin.models import (
    AcademicAssignment as A, AcademicPeriod as P, Career, EvaluationCampaign as C,
    EvaluationInstrument as I, EvaluationInstrumentVersion as V, EvaluationQuestion as Q,
    EvaluationResponse as R, EvaluationScale as Scale, EvaluationScaleOption as Option,
    EvaluationSession as S, Group, PeriodGroup as PG, Subject, Teacher,
)
from app.admin.groups import SHIFT_LABELS
from app.evaluation.results import completed_blocks, valid_numbers
from app.evaluation.service import EvaluationError


def display_score(value):
    """Exact rational ROUND_HALF_UP at two decimals, including negative values."""
    if value is None:
        return "Sin calificación comparable"
    value = Fraction(value)
    cents, remainder = divmod(abs(value.numerator) * 100, value.denominator)
    cents += 2 * remainder >= value.denominator
    sign = "-" if value < 0 and cents else ""
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def _array(query):
    rows = query.subquery()
    pairs = [item for col in rows.c for item in (literal(str(col.name)), col)]
    return select(func.coalesce(func.jsonb_agg(func.jsonb_build_object(*pairs)), cast(literal("[]"), JSONB)))\
        .select_from(rows).scalar_subquery()


def snapshot_statement(period_id, *, career_id=None, period_group_id=None, subject_id=None, shift=None, campaign_id=None):
    """All metadata, facts, sufficient statistics and counts share this statement."""
    assignments = select(
        A.id, A.teacher_id, Teacher.full_name.label("teacher"), A.subject_id, Subject.name.label("subject"),
        A.period_group_id, Group.code.label("group"), Group.shift.label("shift"), Group.career_id,
        Career.name.label("career"), A.is_active,
    ).join(PG, PG.id == A.period_group_id).join(Group, Group.id == PG.group_id).join(Career, Career.id == Group.career_id)\
        .join(Subject, Subject.id == A.subject_id).outerjoin(Teacher, Teacher.id == A.teacher_id)\
        .where(PG.period_id == period_id).cte("period_assignments")
    selected = and_(
        assignments.c.career_id == career_id if career_id else literal(True),
        assignments.c.period_group_id == period_group_id if period_group_id else literal(True),
        assignments.c.subject_id == subject_id if subject_id else literal(True),
        assignments.c.shift == shift if shift else literal(True),
    )
    scopes = select(R.academic_assignment_id.label("assignment_id"), R.instrument_version_id.label("version_id"))\
        .join(S, S.id == R.evaluation_session_id).join(C, C.id == S.campaign_id)\
        .join(PG, PG.id == R.period_group_id).where(
            C.period_id == period_id, PG.period_id == period_id, S.period_group_id == R.period_group_id,
            C.id == campaign_id if campaign_id is not None else literal(True),
        ).distinct().cte("captured_scope")
    used_versions = select(scopes.c.version_id).union(select(C.instrument_version_id).where(
        C.period_id == period_id, C.id == campaign_id if campaign_id is not None else literal(True)))
    blocks = completed_blocks(
        S.campaign_id.in_(select(C.id).where(C.period_id == period_id)),
        A.period_group_id.in_(select(PG.id).where(PG.period_id == period_id)),
        S.campaign_id == campaign_id if campaign_id is not None else literal(True),
    )
    numeric = valid_numbers(blocks)
    stats = select(numeric.c.assignment_id, numeric.c.version_id, numeric.c.campaign_id, numeric.c.question_id,
                   func.sum(numeric.c.value).label("sum"), func.count().label("n"))\
        .group_by(numeric.c.assignment_id, numeric.c.version_id, numeric.c.campaign_id, numeric.c.question_id)
    block_counts = select(blocks.c.assignment_id, blocks.c.version_id, blocks.c.campaign_id,
                          func.count().label("blocks"))\
        .group_by(blocks.c.assignment_id, blocks.c.version_id, blocks.c.campaign_id)
    # DISTINCT sessions must be counted before question joins, not summed across assignments.
    def counts(by_version):
        cols = [assignments.c.teacher_id]
        if by_version:
            cols.append(blocks.c.version_id)
        return select(assignments.c.teacher_id,
            blocks.c.version_id if by_version else cast(literal(None), Integer).label("version_id"),
            func.count(func.distinct(blocks.c.session_id)).label("sessions"),
            func.count(func.distinct(case((selected, blocks.c.session_id)))).label("selected_sessions"),
        ).select_from(blocks).join(assignments, assignments.c.id == blocks.c.assignment_id).group_by(*cols)
    session_counts = counts(True).union_all(counts(False))
    cohorts = select(blocks.c.session_id, blocks.c.version_id,
        func.array_agg(func.distinct(assignments.c.teacher_id)).filter(selected).label("teachers"))\
        .select_from(blocks).join(assignments, assignments.c.id == blocks.c.assignment_id)\
        .group_by(blocks.c.session_id, blocks.c.version_id).cte("session_cohorts")
    cohort_counts = select(cohorts.c.version_id, cohorts.c.teachers, func.count().label("n"))\
        .group_by(cohorts.c.version_id, cohorts.c.teachers)
    capture = select(R.academic_assignment_id.label("assignment_id"), R.instrument_version_id.label("version_id"),
        S.status, (S.expires_at <= func.now()).label("stale"),
        R.completed_at.is_not(None).label("finished"), func.count().label("n"))\
        .join(S, S.id == R.evaluation_session_id).join(C, C.id == S.campaign_id)\
        .where(C.period_id == period_id, S.period_group_id == R.period_group_id,
               C.id == campaign_id if campaign_id is not None else literal(True))\
        .group_by(R.academic_assignment_id, R.instrument_version_id, S.status,
                  S.expires_at <= func.now(), R.completed_at.is_not(None))
    versions = select(V.id, V.instrument_id, V.version_number, I.name.label("instrument"))\
        .join(I, I.id == V.instrument_id).where(V.id.in_(used_versions))
    questions = select(Q.id, Q.instrument_version_id.label("version_id"), Q.text, Q.display_order,
                       Q.scale_id, Scale.name.label("scale"))\
        .join(Scale, Scale.id == Q.scale_id).where(
            Q.instrument_version_id.in_(used_versions), Q.is_active.is_(True), Q.question_type == "SCALE",
            Scale.instrument_version_id == Q.instrument_version_id,
        )
    options = select(Option.scale_id, Option.label, Option.numeric_value, Option.display_order)\
        .join(Scale, Scale.id == Option.scale_id).where(Scale.instrument_version_id.in_(used_versions), Option.is_active.is_(True))
    groups = select(PG.id, Group.code, Group.career_id, Group.shift).join(Group, Group.id == PG.group_id).where(PG.period_id == period_id)
    pending = select(func.count()).select_from(S).join(C, C.id == S.campaign_id).where(
        C.period_id == period_id, S.status.in_(["PREPARED", "IN_PROGRESS"])).scalar_subquery()
    open_campaigns = select(func.count()).select_from(C).where(C.period_id == period_id, C.status == "OPEN").scalar_subquery()
    active_campaign = and_(C.status == "OPEN", C.starts_at <= func.now(), C.ends_at > func.now())
    active_capture = select(func.count()).select_from(C).where(C.period_id == period_id, active_campaign).scalar_subquery()
    active_sessions = select(func.count()).select_from(S).join(C, C.id == S.campaign_id).where(
        C.period_id == period_id, S.expires_at > func.now(),
        (S.status == "IN_PROGRESS") | ((S.status == "PREPARED") & active_campaign),
    ).scalar_subquery()
    return select(func.jsonb_build_object(
        "period", select(func.jsonb_build_object("id", P.id, "name", P.name)).where(P.id == period_id).scalar_subquery(),
        "assignments", _array(select(assignments)), "scopes", _array(select(scopes)),
        "versions", _array(versions), "questions", _array(questions), "options", _array(options),
        "numbers", _array(stats), "blocks", _array(block_counts), "sessions", _array(session_counts),
        "session_cohorts", _array(cohort_counts), "capture", _array(capture),
        "campaigns", _array(select(C.id, C.name, C.status).where(C.period_id == period_id)),
        "groups", _array(groups), "careers", _array(select(Career.id, Career.name)),
        "subjects", _array(select(Subject.id, Subject.name)),
        "pending", pending, "open_campaigns", open_campaigns, "active_capture", active_capture + active_sessions,
        "generated_at", func.statement_timestamp(),
    )).prefix_with("/* edc_analysis_snapshot */")


def _mean(values):
    return sum(values, Fraction()) / len(values) if values else None


def build_report(data, *, career_id=None, period_group_id=None, subject_id=None, version_id=None, shift=None, campaign_id=None):
    if data["period"] is None:
        raise HTTPException(404, "Periodo no encontrado.")
    for identifier, name in [(career_id, "careers"), (period_group_id, "groups"), (subject_id, "subjects"), (version_id, "versions"), (campaign_id, "campaigns")]:
        if identifier is not None and not any(row["id"] == identifier for row in data[name]):
            raise EvaluationError(["Selecciona filtros relacionados con el periodo."])
    if career_id and period_group_id and next(g for g in data["groups"] if g["id"] == period_group_id)["career_id"] != career_id:
        raise EvaluationError(["El grupo no pertenece a la carrera seleccionada."])
    if shift is not None and shift not in SHIFT_LABELS:
        raise EvaluationError(["Selecciona un turno institucional válido."])
    versions = {v["id"]: v for v in data["versions"]}
    campaigns = {c["id"]: c for c in data["campaigns"]}
    questions = defaultdict(list)
    for q in sorted(data["questions"], key=lambda q: (q["display_order"], q["id"])):
        questions[q["version_id"]].append(q)
    scoped = defaultdict(set)
    for scope in data["scopes"]:
        scoped[scope["assignment_id"]].add(scope["version_id"])
    stats = defaultdict(lambda: [0, 0])
    for row in data["numbers"]:
        if campaign_id is not None and row["campaign_id"] != campaign_id:
            continue
        for campaign in (row["campaign_id"], None):
            key = (row["assignment_id"], row["version_id"], row["question_id"], campaign)
            stats[key][0] += row["sum"]
            stats[key][1] += row["n"]
    blocks = defaultdict(int)
    for row in data["blocks"]:
        if campaign_id is not None and row["campaign_id"] != campaign_id:
            continue
        blocks[row["assignment_id"], row["version_id"], row["campaign_id"]] += row["blocks"]
        blocks[row["assignment_id"], row["version_id"], None] += row["blocks"]

    def question_rows(assignment, version, campaign=None):
        rows = []
        for q in questions[version]:
            total, n = stats[assignment, version, q["id"], campaign]
            rows.append({**q, "sum": total, "n": n, "average": Fraction(total, n) if n else None})
        return rows

    def grade(rows):
        valid = [q["average"] for q in rows if q["average"] is not None]
        scales = {q["scale_id"] for q in rows}
        return {"value": _mean(valid) if len(scales) == 1 else None,
                "comparable": len(scales) == 1, "expected": len(rows), "valid": len(valid),
                "missing": len(rows) - len(valid)}

    teachers = {}
    for assignment in sorted(data["assignments"], key=lambda a: (a["teacher"] or "", a["teacher_id"] or 0, a["group"], a["subject"], a["id"])):
        assignment["selected"] = (not career_id or assignment["career_id"] == career_id) and (
            not period_group_id or assignment["period_group_id"] == period_group_id) and (
            not subject_id or assignment["subject_id"] == subject_id) and (
            not shift or assignment["shift"] == shift)
        assignment["provenance"] = "Captura y catálogo actual" if scoped[assignment["id"]] else "Solo catálogo actual; sin versión capturada"
        panels = []
        for version in sorted(scoped[assignment["id"]]):
            rows = question_rows(assignment["id"], version)
            breakdown = []
            for campaign in sorted(campaigns):
                count = blocks[assignment["id"], version, campaign]
                if count:
                    cr = question_rows(assignment["id"], version, campaign)
                    breakdown.append({**campaigns[campaign], "questions": cr, "grade": grade(cr), "blocks": count})
            panels.append({**versions[version], "questions": rows, "grade": grade(rows), "campaigns": breakdown,
                           "blocks": blocks[assignment["id"], version, None], "numeric_answers": sum(q["n"] for q in rows)})
        assignment["versions"] = panels
        if assignment["teacher_id"] is not None:
            teacher = teachers.setdefault(assignment["teacher_id"], {"id": assignment["teacher_id"], "name": assignment["teacher"], "assignments": []})
            teacher["assignments"].append(assignment)

    session_counts = {(row["teacher_id"], row["version_id"]): row for row in data["sessions"]}
    for teacher in teachers.values():
        teacher["selected_assignments"] = [a for a in teacher["assignments"] if a["selected"]]
        teacher["panels"] = []
        teacher_versions = sorted({p["id"] for a in teacher["selected_assignments"] for p in a["versions"]})
        teacher["multiple_versions"] = len(teacher_versions) > 1
        for version in teacher_versions:
            if version_id and version != version_id:
                continue
            pairs = [(a, p) for a in teacher["assignments"] for p in a["versions"] if p["id"] == version]
            valid = [p["grade"]["value"] for a, p in pairs if p["grade"]["value"] is not None]
            selected_valid = [p["grade"]["value"] for a, p in pairs if a["selected"] and p["grade"]["value"] is not None]
            counts = session_counts.get((teacher["id"], version), {"sessions": 0, "selected_sessions": 0})
            teacher["panels"].append({**versions[version], "global": _mean(valid), "global_n": len(valid),
                "comparable": len({q["scale_id"] for q in questions[version]}) == 1,
                "selection": _mean(selected_valid), "selection_n": len(selected_valid),
                "blocks": sum(p["blocks"] for a, p in pairs), "sessions": counts["sessions"],
                "selected_sessions": counts["selected_sessions"], "numeric_answers": sum(p["numeric_answers"] for a, p in pairs)})
        assignments = teacher["assignments"]
        numeric = sum(any(p["numeric_answers"] for p in a["versions"]) for a in assignments)
        teacher["coverage"] = {"identified": len(assignments), "captured": sum(bool(a["versions"]) for a in assignments),
                               "numeric": numeric, "without_numeric": len(assignments) - numeric,
                               "unversioned": sum(not a["versions"] for a in assignments)}
        teacher["incompatible_assignments"] = sum(any(p["numeric_answers"] and not p["grade"]["comparable"] for p in a["versions"]) for a in assignments)
        teacher["comparable_assignments"] = sum(any(p["grade"]["value"] is not None for p in a["versions"]) for a in assignments)
    available_shifts = {g.get("shift") for g in data["groups"] if (not career_id or g["career_id"] == career_id)
                        and (not period_group_id or g["id"] == period_group_id)}
    return {**data, "teachers": list(teachers.values()), "assignments": data["assignments"],
            "filters": {"career_id": career_id, "period_group_id": period_group_id, "subject_id": subject_id,
                        "version_id": version_id, "shift": shift, "campaign_id": campaign_id},
            "shift_options": [(code, label.removeprefix("Turno ")) for code, label in SHIFT_LABELS.items()
                              if code in available_shifts],
            "selected_campaign": next((c for c in data["campaigns"] if c["id"] == campaign_id), None),
            "filtered": any([career_id, period_group_id, subject_id, shift]),
            "historical_universe_complete": False,
            "capture_message": "Provisional · captura pendiente" if data["active_capture"] else "Sin cierre estadístico certificado"}


def analysis_report(db, period_id, **filters):
    query_filters = {k: filters[k] for k in ("career_id", "period_group_id", "subject_id", "shift", "campaign_id") if k in filters}
    data = db.scalar(snapshot_statement(period_id, **query_filters))
    return build_report(data, **filters)
