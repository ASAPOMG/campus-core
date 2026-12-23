"""One special-contract validator, shared by publication, capture and completion."""
from sqlalchemy import select

from app.admin.models import EvaluationQuestion, EvaluationScale, EvaluationScaleOption

GENERIC = "GENERIC_V1"
NATIVE = "EDC_NATIVE_1_10_V1"
CONTRACTS = {GENERIC, NATIVE}


def validate_contract_code(code):
    from app.evaluation.service import EvaluationError
    if code not in CONTRACTS:
        raise EvaluationError(["El contrato del instrumento no es compatible."])


def validate_instrument_contract(db, version):
    from app.evaluation.service import EvaluationError
    code = version.instrument.contract_code
    validate_contract_code(code)
    if code == GENERIC:
        return
    scales = db.scalars(select(EvaluationScale).where(EvaluationScale.instrument_version_id == version.id)).all()
    if len(scales) != 1 or not scales[0].is_active:
        raise EvaluationError(["El instrumento nativo 1–10 requiere una única escala activa."])
    scale = scales[0]
    options = db.scalars(select(EvaluationScaleOption).where(EvaluationScaleOption.scale_id == scale.id)).all()
    questions = db.scalars(select(EvaluationQuestion).where(EvaluationQuestion.instrument_version_id == version.id)).all()
    valid_options = len(options) == 10 and all(o.is_active and type(o.numeric_value) is int
        and 1 <= o.numeric_value <= 10 and o.display_order == o.numeric_value for o in options)
    if not valid_options or {o.numeric_value for o in options} != set(range(1, 11)):
        raise EvaluationError(["La escala nativa requiere exactamente diez opciones activas, únicas y ordenadas del 1 al 10."])
    scored = [q for q in questions if q.question_type == "SCALE"]
    if not any(q.is_active for q in scored) or any(q.scale_id != scale.id for q in scored):
        raise EvaluationError(["Las preguntas de puntuación deben utilizar la escala 1–10 de esta versión."])
