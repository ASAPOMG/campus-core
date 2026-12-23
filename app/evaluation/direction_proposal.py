"""Exact-text proposal drafts; no synthetic defaults and no implicit publication."""
from app.admin.models import EvaluationInstrument, EvaluationInstrumentVersion, EvaluationScale, EvaluationScaleOption, EvaluationQuestion
from app.evaluation.institutional import SCALE
from app.evaluation.institutional_models import InstrumentProposal
from app.evaluation.service import EvaluationError


def create_direction_proposal(db, name, questions, *, kind, required_decision=None):
    expected={"teacher":10,"coordinator":2}.get(kind)
    if expected is None or len(questions)!=expected:
        raise EvaluationError(["El cuestionario requiere diez preguntas docentes o dos de coordinación."])
    if any(not isinstance(q,str) or not q.strip() or q!=q.upper() for q in questions):
        raise EvaluationError(["Entrega los textos completos en MAYÚSCULAS; no se reescribirán automáticamente."])
    if required_decision is not None and type(required_decision) is not bool:
        raise EvaluationError(["La obligatoriedad requiere una decisión explícita."])
    instrument=EvaluationInstrument(name=name,contract_code="GENERIC_V1",is_active=True)
    db.add(instrument);db.flush()
    version=EvaluationInstrumentVersion(instrument_id=instrument.id,version_number=1,status="DRAFT")
    db.add(version);db.flush()
    db.add(InstrumentProposal(version_id=version.id,ratified=False,required_decision=required_decision))
    scale=EvaluationScale(instrument_version_id=version.id,name="FRECUENCIA - PROPUESTA DE DIRECCIÓN",is_active=True)
    db.add(scale);db.flush()
    for order,(label,value) in enumerate(SCALE,1):
        db.add(EvaluationScaleOption(scale_id=scale.id,label=label,numeric_value=value,display_order=order,is_active=True))
    for order,text in enumerate(questions,1):
        db.add(EvaluationQuestion(instrument_version_id=version.id,text=text,question_type="SCALE",
            scale_id=scale.id,display_order=order,is_required=required_decision is True,is_active=True))
    db.flush()
    return version
