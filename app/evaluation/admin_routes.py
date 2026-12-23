from app.core.academic_locks import academic_write
import csv
import io
import os
import zipfile
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import String, cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.admin.context import admin_context
from app.admin.groups import SHIFT_LABELS
from app.admin.models import AcademicAssignment, AcademicPeriod, EvaluationCampaign, EvaluationInstrumentVersion, EvaluationResponse, EvaluationSession, Group, PeriodGroup
from app.auth.models import User
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.templates import templates
from app.evaluation.service import (
    CAMPAIGN_DRAFT,
    CAMPAIGN_OPEN,
    CampaignFormData,
    EvaluationError,
    cancel_session,
    ensure_campaign_version_is_changeable,
    evaluable_assignments,
    form_data_from_campaign,
    get_campaign_or_404,
    get_period_group_or_404,
    open_campaign,
    prepare_evaluation_session,
    validate_campaign_form,
    update_campaign_context,
)
from app.evaluation.instruments import published_versions
from app.evaluation.results import aggregate_results, result_choices
from app.evaluation.results_analysis import analysis_report, display_score
from app.evaluation.results_presentation import paginate, charts, capture_states, teacher_cards, filter_order_teachers
from app.evaluation import campaign_management as management
from app.evaluation.campaign_audit import CampaignAudit
from app.evaluation.institutional_models import SessionExtension
from app.core.permissions import grants_for, register, require_grants

register('GET','/admin/evaluaciones/convocatorias/{campaign_id}/revisar','evaluacion.campanas.consultar')
register('GET','/admin/evaluaciones/resultados/reporte-paquete',
         'evaluacion.resultados.consultar','evaluacion.comentarios.consultar')


router = APIRouter(prefix="/admin/evaluaciones", tags=["evaluation-admin"])
CampaignSuccess = Literal["created", "updated", "opened", "closed", "prepared", "cancelled"]
SUCCESS_MESSAGES = {
    "created": "Convocatoria creada correctamente como borrador.",
    "updated": "Convocatoria actualizada correctamente.",
    "opened": "Convocatoria abierta correctamente.",
    "closed": "Convocatoria cerrada correctamente.",
    "prepared": "Sesión anónima preparada correctamente.",
    "cancelled": "Sesión cancelada correctamente.",
}


def report_campaign(db, period_id, requested=None):
    """Select one campaign explicitly; never pool campaigns in an interactive result."""
    if requested is not None:
        return requested  # Membership in the period is checked by build_report.
    return db.scalar(select(EvaluationCampaign.id).where(EvaluationCampaign.period_id == period_id)
                     .order_by(EvaluationCampaign.starts_at.desc(), EvaluationCampaign.id.desc()).limit(1))


def render_analysis(request, db, user, period_id, career_id, period_group_id, subject_id, version_id, campaign_id,
                    *, teacher_id=None, assignment_id=None, page=1, turn="all", score_range="all",
                    order="name"):
    report, teacher, assignment, errors = None, None, None, []
    teachers_before_view = []
    teacher_outside_rank = False
    if period_id is None:
        period_id = db.scalar(select(AcademicPeriod.id).order_by(
            AcademicPeriod.is_active.desc(), AcademicPeriod.start_date.desc(), AcademicPeriod.id.desc()).limit(1))
    if period_id is not None:
        campaign_id = report_campaign(db, period_id, campaign_id)
    filters = dict(career_id=career_id, period_group_id=period_group_id, subject_id=subject_id, version_id=version_id)
    filters["campaign_id"] = campaign_id
    view_filters = dict(turn=turn, score_range=score_range, order=order)
    if period_id is not None:
        try:
            report = analysis_report(db, period_id, **filters, shift=None if turn == "all" else turn)
            teachers_before_view = report["teachers"]
            filter_order_teachers(report, score_range=score_range, order=order)
        except EvaluationError as error:
            errors = error.errors
            report = None
        if report is not None:
            if teacher_id is not None:
                teacher = next((t for t in report["teachers"] if t["id"] == teacher_id), None)
                if teacher is None:
                    teacher = next((t for t in teachers_before_view
                                    if t["id"] == teacher_id and t["selected_assignments"]), None)
                    teacher_outside_rank = teacher is not None
                if teacher is None:
                    raise HTTPException(404, "Docente sin asignaciones identificables en el periodo.")
            if assignment_id is not None:
                assignment = next((a for a in report["assignments"] if a["id"] == assignment_id), None)
                if assignment is None or not assignment["selected"]:
                    raise HTTPException(404, "Asignación no encontrada en el periodo.")
            canonical_page = paginate(report, page)
            if page != canonical_page:
                from urllib.parse import urlencode
                return RedirectResponse(request.url.path + "?" + urlencode({"period_id": period_id,
                    **{k: v for k, v in filters.items() if v is not None}, **view_filters,
                    "page": canonical_page}), status_code=303)
            for item in report["assignments"]:
                item["capture_states"] = capture_states(report, item)
            report["charts"] = charts(report, [assignment] if assignment else (
                teacher["selected_assignments"] if teacher else report["teacher_page"]),
                "question" if assignment else ("assignment" if teacher else "teacher"))
            report["teacher_cards"] = teacher_cards(report, report["teacher_page"])
            report["selection_group_count"] = len({a["period_group_id"] for t in report["teachers"]
                                                    for a in t["selected_assignments"]})
            report["focus_card"] = next((c for c in report["teacher_cards"] if c["id"] == teacher_id), None)
            if report["focus_card"] is None and teacher is not None:
                report["focus_card"] = teacher_cards(report, [teacher])[0]
    template = "evaluation_results_assignment.html" if assignment_id is not None else (
        "evaluation_results_teacher.html" if teacher_id is not None else "evaluation_results_teachers.html")
    params = {"period_id": period_id, **{k: v for k, v in filters.items() if v is not None}, **view_filters}
    def url(path, **extra):
        from urllib.parse import urlencode
        return path + "?" + urlencode({**params, "page": page, **extra})
    report_bundle_available = _report_bundle_available(db, user, period_id, campaign_id)
    return templates.TemplateResponse(template, admin_context(
        request, user, report=report, teacher=teacher, assignment=assignment, errors=errors,
        periods=db.execute(select(AcademicPeriod.id, AcademicPeriod.name).order_by(AcademicPeriod.start_date.desc())).all(),
        period_id=period_id, filters=filters, view_filters=view_filters, score=display_score, result_url=url, page=page,
        report_bundle_available=report_bundle_available, teacher_outside_rank=teacher_outside_rank,
    ), status_code=400 if errors else 200)


def _report_bundle_available(db, user, period_id, campaign_id):
    if period_id is None or campaign_id is None:
        return False
    try:
        from app.evaluation.comments import PERMISSION as COMMENTS_PERMISSION, reader_binding
        user_id, email, approved = reader_binding()
        if user.id != user_id or user.email.lower() != email:
            return False
        require_grants(grants_for(user), COMMENTS_PERMISSION)
        return db.scalar(select(EvaluationCampaign.id).where(
            EvaluationCampaign.period_id == period_id,
            EvaluationCampaign.id == campaign_id,
            EvaluationCampaign.id.in_(approved)).limit(1)) is not None
    except Exception:
        return False


def export_campaign(db, filters):
    """Require the selected campaign; exports must never fall back to another one."""
    period_id, campaign_id = filters["period_id"], filters["campaign_id"]
    if period_id is None or campaign_id is None:
        raise HTTPException(400, "Selecciona un periodo y una campaña para exportar.")
    found = db.scalar(select(EvaluationCampaign.id).where(
        EvaluationCampaign.id == campaign_id, EvaluationCampaign.period_id == period_id))
    if found is None:
        raise HTTPException(404, "Campaña no encontrada en el periodo seleccionado.")
    return campaign_id


def analysis_filters(period_id: str | None = None, career_id: str | None = None,
                     period_group_id: str | None = None, subject_id: str | None = None, version_id: str | None = None,
                     campaign_id: str | None = None):
    # Native GET forms submit blank optional selects; preserve strict validation for other input.
    values = dict(period_id=period_id, career_id=career_id, period_group_id=period_group_id,
                  subject_id=subject_id, version_id=version_id, campaign_id=campaign_id)
    for name, value in values.items():
        try:
            values[name] = int(value) if value not in (None, "") else None
            if values[name] is not None and values[name] <= 0:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Selecciona identificadores enteros positivos.") from None
    return values


def result_view_filters(turn: str = "all", score_range: str = "all", selection: str = "all",
                        order: str = "name"):
    allowed = {
        "turn": {"all", "TM", "TV", "TS"},
        "score_range": {"all", "lt7", "7_8", "8_9", "9_10"},
        "selection": {"all"},
        "order": {"score_desc", "score_asc", "name"},
    }
    values = {"turn": turn, "score_range": score_range, "selection": selection, "order": order}
    if any(values[name] not in choices for name, choices in allowed.items()):
        raise HTTPException(422, "Selecciona una opción válida para los filtros de resultados.")
    return {name: value for name, value in values.items() if name != "selection"}


@router.get("/resultados/docentes", response_class=HTMLResponse)
def results_teachers(request: Request, filters: dict = Depends(analysis_filters),
                     view_filters: dict = Depends(result_view_filters), page: int = Query(1, gt=0),
                     db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return render_analysis(request, db, current_user, **filters, **view_filters, page=page)


@router.get("/resultados/docentes/{teacher_id}", response_class=HTMLResponse)
def results_teacher(teacher_id: int, request: Request, filters: dict = Depends(analysis_filters),
                    view_filters: dict = Depends(result_view_filters), page: int = Query(1, gt=0),
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return render_analysis(request, db, current_user, **filters, **view_filters, teacher_id=teacher_id, page=page)


@router.get("/resultados/asignaciones/{assignment_id}", response_class=HTMLResponse)
def results_assignment(assignment_id: int, request: Request, filters: dict = Depends(analysis_filters),
                       view_filters: dict = Depends(result_view_filters), page: int = Query(1, gt=0),
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return render_analysis(request, db, current_user, **filters, **view_filters, assignment_id=assignment_id, page=page)


@router.get("/resultados/reporte-imprimible", response_class=HTMLResponse)
def results_print_report(request: Request, filters: dict = Depends(analysis_filters),
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if any(filters[name] is not None for name in ("career_id", "period_group_id", "subject_id", "version_id")):
        raise HTTPException(400, "El reporte completo sólo admite selección por periodo.")
    period_id = filters["period_id"]
    campaign_id = export_campaign(db, filters)
    report, errors = None, []
    if period_id is not None:
        try:
            report = analysis_report(db, period_id, career_id=filters["career_id"],
                period_group_id=filters["period_group_id"], subject_id=filters["subject_id"],
                version_id=filters["version_id"], campaign_id=campaign_id)
            report["teacher_cards"] = teacher_cards(report)
        except EvaluationError as error:
            errors = error.errors
    return templates.TemplateResponse("evaluation_results_print.html", admin_context(
        request, current_user, report=report, errors=errors, period_id=period_id,
        filters=filters, score=display_score,
    ), headers={"Cache-Control": "no-store, private, max-age=0", "Pragma": "no-cache",
                "Expires": "0", "X-Robots-Tag": "noindex, nofollow, noarchive",
                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Vary": "Cookie",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"},
       status_code=400 if errors else 200)


def _report_csv(report):
    def safe_cell(value):
        if value is None:
            return ""
        value = str(value)
        if value.lstrip(" \t\r\n")[:1] in {"=", "+", "-", "@"}:
            return "'" + value
        return value

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    def write_row(values):
        writer.writerow([safe_cell(value) for value in values])
    campaign = next((c["name"] for c in report["campaigns"] if c["id"] == report["filters"].get("campaign_id")), "")
    write_row(["Tipo de calificación", "Docente", "Carrera", "Grupo", "Materia",
        "Instrumento", "Versión", "Pregunta", "Calificación", "Respuestas", "Periodo académico", "Turno", "Campaña"])
    for card in teacher_cards(report):
        for series in card["series"]:
            score = ("No comparable (escalas incompatibles)" if series["headline"]["state"] == "Escalas incompatibles"
                     else series["headline"]["formatted"])
            write_row(["General", card["name"], "", "", "", series["version"]["instrument"],
                series["version"]["version_number"], "", score, series["headline"]["n"], report["period"]["name"],
                "Turno seleccionado" if report["filters"].get("shift") else "Todos los turnos", campaign])
        for career in card["career_scores"]:
            for series in career["series"]:
                score = ("No comparable (escalas incompatibles)" if series["score"]["state"] == "Escalas incompatibles"
                         else series["score"]["formatted"])
                write_row(["Por carrera", card["name"], career["name"], "", "",
                    series["version"]["instrument"], series["version"]["version_number"], "", score,
                    series["score"]["n"], report["period"]["name"],
                    "Turno seleccionado" if report["filters"].get("shift") else "Todos los turnos", campaign])
            for turn in career["turns"]:
                for series in turn["series"]:
                    write_row(["Por carrera y turno", card["name"], career["name"], "", "",
                        series["version"]["instrument"], series["version"]["version_number"], "",
                        series["score"]["formatted"], series["score"]["n"], report["period"]["name"], turn["label"], campaign])
        for assignment in card["selected_assignments"]:
            for panel in assignment["versions"]:
                grade = (display_score(panel["grade"]["value"]) if panel["grade"]["value"] is not None
                         and panel["grade"]["comparable"] else "Sin calificación comparable")
                write_row(["Por materia", card["name"], assignment["career"], assignment["group"],
                    assignment["subject"], panel["instrument"], panel["version_number"], "", grade,
                    f'{panel["grade"]["valid"]}/{panel["grade"]["expected"]}', report["period"]["name"],
                    SHIFT_LABELS.get(assignment["shift"], "Turno pendiente de validar"), campaign])
                for question in panel["questions"]:
                    write_row(["Por pregunta", card["name"], assignment["career"], assignment["group"],
                        assignment["subject"], panel["instrument"], panel["version_number"],
                        f'{question["display_order"]}. {question["text"]}',
                        display_score(question["average"]) if question["average"] is not None else "Sin respuestas",
                        question["n"], report["period"]["name"],
                        SHIFT_LABELS.get(assignment["shift"], "Turno pendiente de validar"), campaign])
    return ("\ufeff" + output.getvalue()).encode("utf-8")


@router.get("/resultados/reporte-descarga")
def results_download_report(filters: dict = Depends(analysis_filters),
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if any(filters[name] is not None for name in ("career_id", "period_group_id", "subject_id", "version_id")):
        raise HTTPException(400, "La descarga completa sólo admite selección por periodo.")
    period_id = filters["period_id"]
    campaign_id = export_campaign(db, filters)
    try:
        report = analysis_report(db, period_id, campaign_id=campaign_id)
    except EvaluationError as error:
        raise HTTPException(400, detail=error.errors) from None

    return Response(_report_csv(report), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="reporte-evaluacion-docente-periodo-{period_id}.csv"',
        "Cache-Control": "no-store, private, max-age=0", "Pragma": "no-cache", "Expires": "0",
        "X-Robots-Tag": "noindex, nofollow, noarchive", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer", "Vary": "Cookie"})


@router.get("/resultados/reporte-paquete")
def results_download_bundle(request: Request, filters: dict = Depends(analysis_filters),
                            db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if any(filters[name] is not None for name in ("career_id", "period_group_id", "subject_id", "version_id")):
        raise HTTPException(400, "La descarga completa sólo admite selección por periodo.")
    period_id = filters["period_id"]
    if period_id is None:
        raise HTTPException(400, "Selecciona un periodo y una campaña para exportar.")
    try:
        from app.evaluation.comments import PERMISSION as COMMENTS_PERMISSION, reader_binding, WHITESPACE
        user_id, email, approved = reader_binding()
        current = db.scalar(select(User).where(User.id == current_user.id).with_for_update(read=True)
                            .execution_options(populate_existing=True))
        if current is None:
            raise HTTPException(403, "Descarga no habilitada.")
        require_grants(grants_for(current), COMMENTS_PERMISSION)
        if current.id != user_id or current.email.lower() != email:
            raise HTTPException(403, "Descarga no habilitada.")
        campaigns = db.execute(select(EvaluationCampaign.id, EvaluationCampaign.name).where(
            EvaluationCampaign.period_id == period_id,
            EvaluationCampaign.id.in_(approved)).order_by(EvaluationCampaign.id)).all()
        if not campaigns:
            raise HTTPException(403, "No hay comentarios autorizados para este periodo.")
        selected_campaign = export_campaign(db, filters)
        if selected_campaign not in {c.id for c in campaigns}:
            raise HTTPException(403, "No hay comentarios autorizados para la campaña seleccionada.")
        report = analysis_report(db, period_id, campaign_id=selected_campaign)
        report["teacher_cards"] = teacher_cards(report)
        print_response = templates.TemplateResponse("evaluation_results_print.html", admin_context(
            request, current, report=report, errors=[], period_id=period_id, filters=filters, score=display_score))
        html = print_response.body.decode("utf-8")
        css_root = os.path.join(os.path.dirname(__file__), "..", "static", "css")
        css_parts = []
        for name in ("styles.css", "results.css"):
            with open(os.path.join(css_root, name), encoding="utf-8") as source:
                css_parts.append(source.read())
        css = "\n".join(css_parts)
        html = html.replace("</head>", "<style>" + css + "</style></head>", 1)
        html = html.replace("</body>", "<script>document.querySelector('[data-print-report]')?.addEventListener('click',()=>window.print());</script></body>", 1)
        comments_parts = ["Comentarios generales", report["period"]["name"],
            "Los comentarios pueden contener datos personales. Uso restringido; no distribuir sin autorización."]
        for campaign in campaigns:
            if campaign.id != selected_campaign:
                continue
            values = db.scalars(select(SessionExtension.comment).join(EvaluationSession,
                EvaluationSession.id == SessionExtension.session_id).where(
                    EvaluationSession.campaign_id == campaign.id,
                    EvaluationSession.status == "COMPLETED", EvaluationSession.completed_at.is_not(None),
                    SessionExtension.comment.is_not(None),
                    func.length(func.btrim(SessionExtension.comment, WHITESPACE)) > 0
                ).order_by(func.md5(cast(SessionExtension.session_id, String)))).all()
            comments_parts.extend(["", campaign.name])
            comments_parts.extend(f"Comentario {i}:\n{value}" for i, value in enumerate(values, 1))
            db.add(CampaignAudit(campaign_id=campaign.id, operator_id=current.id,
                action="COMMENTS_EXPORT", before={}, after={"count": len(values), "format": "zip_txt"}))
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(f"reporte-docentes-periodo-{period_id}.html", html.encode("utf-8"))
            bundle.writestr(f"reporte-docentes-periodo-{period_id}.csv", _report_csv(report))
            bundle.writestr(f"comentarios-periodo-{period_id}.txt", "\n\n".join(comments_parts).encode("utf-8"))
        db.commit()
        return Response(archive.getvalue(), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="reporte-docente-completo-periodo-{period_id}.zip"',
            "Cache-Control": "no-store, private, max-age=0", "Pragma": "no-cache", "Expires": "0",
            "X-Robots-Tag": "noindex, nofollow, noarchive", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "Vary": "Cookie"})
    except HTTPException:
        db.rollback()
        raise
    except EvaluationError as error:
        db.rollback()
        raise HTTPException(400, detail=error.errors) from None
    except Exception:
        db.rollback()
        raise HTTPException(503, "No se pudo generar el paquete de reportes.") from None


@router.get("/resultados", response_class=HTMLResponse)
def results_view(request: Request, campaign_id: int | None = None, period_group_id: int | None = None,
                 version_id: int | None = None, db: Session = Depends(get_db),
                 current_user: User = Depends(get_current_user)):
    report, errors = None, []
    campaigns, groups, versions = result_choices(db, campaign_id)
    if campaign_id is not None and not any(item.id == campaign_id for item in campaigns):
        errors = ["Selecciona una campaña válida."]
    elif campaign_id and period_group_id and version_id:
        try:
            report = aggregate_results(db, campaign_id, period_group_id, version_id)
        except EvaluationError as error:
            errors = error.errors
    elif period_group_id is not None or version_id is not None:
        errors = ["Selecciona campaña, grupo y versión del instrumento."]
    return templates.TemplateResponse("evaluation_results.html", admin_context(
        request, current_user, campaigns=campaigns, groups=groups, versions=versions,
        campaign_id=campaign_id, period_group_id=period_group_id, version_id=version_id,
        report=report, errors=errors,
    ), status_code=400 if errors else 200)


def render_campaign_form(
    request: Request, current_user: User, *, form_data: CampaignFormData, title: str,
    description: str, action: str, submit_label: str, campaign: EvaluationCampaign | None,
    db: Session, errors: list[str] | None = None, response_status: int = status.HTTP_200_OK, extra: dict | None = None,
):
    extra=extra if extra is not None else management.values_for(db,campaign)
    return templates.TemplateResponse(
        "evaluation_campaign_form.html",
        admin_context(
            request, current_user, form_data=form_data, form_title=title,
            form_description=description, form_action=action, submit_label=submit_label,
            campaign=campaign, periods=db.scalars(select(AcademicPeriod).order_by(AcademicPeriod.start_date.desc())).all(),
            common_entry_enabled=os.environ.get("EDC_COMMON_ENABLED")=="1",
            published_instrument_versions=published_versions(db),
            extra=extra,groups=db.scalars(select(PeriodGroup).join(Group).where(
                PeriodGroup.period_id==int(form_data.period_id) if form_data.period_id.isdigit() else False,
                PeriodGroup.is_active.is_(True),Group.is_active.is_(True)).order_by(Group.code)).all(),
            errors=errors or [],
        ),
        status_code=response_status,
    )


@router.get("/convocatorias", response_class=HTMLResponse)
def campaign_list(
    request: Request, success: CampaignSuccess | None = None, error: str = Query(""), db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    campaigns = db.scalars(
        select(EvaluationCampaign)
        .options(joinedload(EvaluationCampaign.period), joinedload(EvaluationCampaign.instrument_version).joinedload(EvaluationInstrumentVersion.instrument))
        .order_by(EvaluationCampaign.starts_at.desc(), EvaluationCampaign.id.desc())
    ).all()
    return templates.TemplateResponse(
        "evaluation_campaign_list.html",
        admin_context(request, current_user, campaigns=campaigns, local_display=management.local_display,
            success_message=SUCCESS_MESSAGES.get(success), error_message=error or None),
    )


@router.get("/convocatorias/nueva", response_class=HTMLResponse)
def campaign_create_form(
    request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    active_period = db.scalar(select(AcademicPeriod).where(AcademicPeriod.is_active.is_(True)))
    return render_campaign_form(
        request, current_user, form_data=CampaignFormData(str(active_period.id) if active_period else "", "", "", "", ""),
        title="Nueva convocatoria", description="Crea una convocatoria en borrador y, cuando esté lista, asígnale una versión publicada.",
        action="/admin/evaluaciones/convocatorias", submit_label="Crear convocatoria", campaign=None, db=db,
    )


async def campaign_submission(request:Request):return await request.form()


def campaign_local_form(campaign):
    result=form_data_from_campaign(campaign)
    result.starts_at=management.local_input(campaign.starts_at);result.ends_at=management.local_input(campaign.ends_at)
    return result


def render_review(request,db,user,campaign,form,extra,validated,*,operation='SAVE'):
    signed_extra=dict(extra,_operation=operation)
    token=management.confirmation(user,form,signed_extra,management.snapshot(db,campaign),campaign.id if campaign else None)
    audits=db.scalars(select(CampaignAudit).where(CampaignAudit.campaign_id==campaign.id)
        .order_by(CampaignAudit.id.desc()).limit(20)).all() if campaign else []
    return templates.TemplateResponse('evaluation_campaign_review.html',admin_context(request,user,campaign=campaign,
        form_data=form,extra=extra,validated=validated,confirmation=token,operation=operation,audits=audits,
        local_display=management.local_display,action=(f'/admin/evaluaciones/convocatorias/{campaign.id}' if campaign else '/admin/evaluaciones/convocatorias')
        +('/abrir' if operation=='OPEN' else '')))


def save_campaign_submission(request,db,user,submitted,campaign=None):
    form=CampaignFormData(*(str(submitted.get(k,'')) for k in ('period_id','name','starts_at','ends_at','instrument_version_id')))
    extra={'group_ids':sorted(set(str(v) for v in submitted.getlist('group_ids'))),
        'entry_enabled':submitted.get('entry_enabled')=='on','coordinator_version_id':str(submitted.get('coordinator_version_id','')),
        'coordinator_scope':str(submitted.get('coordinator_scope','GROUP')),'comment_enabled':submitted.get('comment_enabled')=='on'}
    try:
        validated=management.validate(db,form,extra,campaign)
        if not submitted.get('confirmation'):return render_review(request,db,user,campaign,form,extra,validated)
        digest=management.verify_confirmation(str(submitted['confirmation']),user,form,dict(extra,_operation='SAVE'),
            management.snapshot(db,campaign),campaign.id if campaign else None)
        management.apply(db,user,form,extra,campaign,validated,digest);db.commit()
    except (EvaluationError,IntegrityError) as error:
        db.rollback()
        errors=error.errors if isinstance(error,EvaluationError) else ['La solicitud ya fue procesada o cambió la configuración. Recarga antes de continuar.']
        return render_campaign_form(request,user,form_data=form,title='Editar convocatoria' if campaign else 'Nueva convocatoria',
            description='',action=f'/admin/evaluaciones/convocatorias/{campaign.id}' if campaign else '/admin/evaluaciones/convocatorias',
            submit_label='Revisar configuración',campaign=campaign,db=db,errors=errors,response_status=400,extra=extra)
    return RedirectResponse('/admin/evaluaciones/convocatorias?success='+('updated' if campaign else 'created'),status_code=303)


@router.post('/convocatorias')
@academic_write
def campaign_create(request:Request,submitted=Depends(campaign_submission),db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    return save_campaign_submission(request,db,current_user,submitted)


@router.get("/convocatorias/{campaign_id}/editar", response_class=HTMLResponse)
def campaign_edit_form(
    campaign_id: int, request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    campaign = get_campaign_or_404(db, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
    return render_campaign_form(request, current_user, form_data=campaign_local_form(campaign), title="Editar convocatoria", description="", action=f"/admin/evaluaciones/convocatorias/{campaign.id}", submit_label="Revisar configuración", campaign=campaign, db=db)


@router.post("/convocatorias/{campaign_id}")
@academic_write
def campaign_update(
    campaign_id: int, request: Request, submitted=Depends(campaign_submission),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    campaign = get_campaign_or_404(db, campaign_id, lock=True)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
    return save_campaign_submission(request,db,current_user,submitted,campaign)


@router.get('/convocatorias/{campaign_id}/revisar')
def campaign_review(campaign_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(get_current_user)):
    campaign=get_campaign_or_404(db,campaign_id)
    if campaign is None:raise HTTPException(404)
    form=campaign_local_form(campaign);extra=management.values_for(db,campaign)
    validated=management.validate(db,form,extra)
    return render_review(request,db,user,campaign,form,extra,validated,operation='OPEN')


@router.post("/convocatorias/{campaign_id}/abrir")
@academic_write
def campaign_open(campaign_id: int, request:Request,submitted=Depends(campaign_submission),db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    campaign = get_campaign_or_404(db, campaign_id, lock=True)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
    try:
        if campaign.status=='CLOSED':raise EvaluationError(['La convocatoria está cerrada. Crea una nueva convocatoria.'])
        form=campaign_local_form(campaign);extra=management.values_for(db,campaign)
        validated=management.validate(db,form,extra)
        if not submitted.get('confirmation'):return render_review(request,db,_current_user,campaign,form,extra,validated,operation='OPEN')
        digest=management.verify_confirmation(str(submitted['confirmation']),_current_user,form,dict(extra,_operation='OPEN'),management.snapshot(db,campaign),campaign.id)
        before=management.snapshot(db,campaign)
        open_campaign(db, campaign)
        management.audit(db,campaign,_current_user,'OPEN',before,request_key=digest)
        db.commit()
    except (EvaluationError, IntegrityError) as error:
        db.rollback()
        message = error.errors if isinstance(error, EvaluationError) else ["Ya existe una convocatoria abierta para este periodo."]
        return RedirectResponse("/admin/evaluaciones/convocatorias?error=" + message[0], status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse("/admin/evaluaciones/convocatorias?success=opened", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/convocatorias/{campaign_id}/cerrar")
@academic_write
def campaign_close(campaign_id: int, db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    campaign = get_campaign_or_404(db, campaign_id, lock=True)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
    before=management.snapshot(db,campaign)
    campaign.status = "CLOSED"
    management.audit(db,campaign,_current_user,'CLOSE',before)
    db.commit()
    return RedirectResponse("/admin/evaluaciones/convocatorias?success=closed", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/sesiones", response_class=HTMLResponse)
def session_list(
    request: Request, campaign_id: str = Query(""), success: CampaignSuccess | None = None, error: str = Query(""),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    campaigns = db.scalars(
        select(EvaluationCampaign)
        .options(
            joinedload(EvaluationCampaign.period),
            joinedload(EvaluationCampaign.instrument_version).joinedload(EvaluationInstrumentVersion.instrument),
        )
        .order_by(EvaluationCampaign.starts_at.desc())
    ).all()
    selected = next((campaign for campaign in campaigns if str(campaign.id) == campaign_id), None)
    if selected is None:
        selected = next((campaign for campaign in campaigns if campaign.status == CAMPAIGN_OPEN), None)
    period_groups = []
    if selected:
        period_groups = db.scalars(
            select(PeriodGroup)
            .join(PeriodGroup.group)
            .options(joinedload(PeriodGroup.group).joinedload(Group.career))
            .where(PeriodGroup.period_id == selected.period_id)
            .order_by(Group.code)
        ).unique().all()
    session_query = select(EvaluationSession).options(
        joinedload(EvaluationSession.campaign), joinedload(EvaluationSession.period_group).joinedload(PeriodGroup.group)
    ).order_by(EvaluationSession.created_at.desc())
    if selected:
        session_query = session_query.where(EvaluationSession.campaign_id == selected.id)
    sessions = db.scalars(session_query).all()
    response_counts = {
        session_id: (total, completed)
        for session_id, total, completed in db.execute(
            select(
                EvaluationResponse.evaluation_session_id,
                func.count(EvaluationResponse.id),
                func.count(EvaluationResponse.id).filter(EvaluationResponse.completed_at.is_not(None)),
            )
            .group_by(EvaluationResponse.evaluation_session_id)
        ).all()
    }
    return templates.TemplateResponse(
        "evaluation_session_list.html",
        admin_context(request, current_user, campaigns=campaigns, selected_campaign=selected, period_groups=period_groups, sessions=sessions,
                      evaluation_counts={group.id: (len(evaluable_assignments(db, group)), db.scalar(select(func.count()).select_from(AcademicAssignment).where(AcademicAssignment.period_group_id == group.id, AcademicAssignment.is_active.is_(True))) or 0) for group in period_groups},
                      response_counts=response_counts,
                      success_message=SUCCESS_MESSAGES.get(success), error_message=error or None),
    )


@router.post("/sesiones/preparar")
def session_prepare(
    campaign_id: str = Form(""), period_group_id: str = Form(""), db: Session = Depends(get_db), _current_user: User = Depends(get_current_user),
):
    campaign = get_campaign_or_404(db, int(campaign_id)) if campaign_id.isdigit() else None
    period_group = get_period_group_or_404(db, int(period_group_id)) if period_group_id.isdigit() else None
    if campaign is None or period_group is None:
        return RedirectResponse("/admin/evaluaciones/sesiones?error=Selecciona una convocatoria y grupo válidos.", status_code=status.HTTP_303_SEE_OTHER)
    try:
        _session, token, _evaluable, _pending = prepare_evaluation_session(db, campaign, period_group)
        db.commit()
    except EvaluationError as error:
        db.rollback()
        return RedirectResponse(f"/admin/evaluaciones/sesiones?campaign_id={campaign.id}&error={error.errors[0]}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(f"/evaluar/s/{token}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/sesiones/{session_id}/cancelar")
def session_cancel(session_id: int, db: Session = Depends(get_db), _current_user: User = Depends(get_current_user)):
    session = db.get(EvaluationSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Sesión no encontrada.")
    try:
        cancel_session(db, session)
        db.commit()
    except EvaluationError as error:
        db.rollback()
        return RedirectResponse(f"/admin/evaluaciones/sesiones?campaign_id={session.campaign_id}&error={error.errors[0]}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(f"/admin/evaluaciones/sesiones?campaign_id={session.campaign_id}&success=cancelled", status_code=status.HTTP_303_SEE_OTHER)
