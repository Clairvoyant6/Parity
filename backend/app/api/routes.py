import logging
import re
from hashlib import sha256
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import AuditError
from app.models.analysis import AnalysisJob, AuditExplanation, AuditSource, Scenario, utc_now
from app.models.audit_config import AuditConfig, ScenarioConfig
from app.models.audit_snapshot import AuditSnapshot, Explanation, HistoricalSnapshot
from app.services.analysis_repository import (
    decode, encode, get_analysis, get_source, history, iso, persist, read_snapshot, save_scenario, store_source, summary,
)
from app.services.audit_service import execute
from app.services.bias_engine import legacy_config
from app.services.csv_input import MAX_COLUMNS, MAX_ROWS, PROFILE_ROWS, preview_csv, read_upload
from app.services.dataset_catalog import get_dataset_catalog
from app.services.explanation_service import explanation
from app.services.jobs import cancel, enqueue, retry_save, view
from app.services.report_service import generate_pdf_report
from app.services.scenario_service import candidates, run_scenario

router = APIRouter()
logger = logging.getLogger(__name__)
sync_slot = BoundedSemaphore(1)
pending_lock = Lock()
pending_snapshots = {}


def parse_config(config, target, sensitive, domain):
    if config is not None:
        if target is not None or sensitive is not None:
            raise AuditError("mixed_configuration", "Submit either configuration JSON or legacy form roles.", "configuration")
        try:
            return AuditConfig.model_validate_json(config), False
        except ValidationError as exc:
            fields = [{"field": ".".join(map(str, error["loc"])), "message": error["msg"]}
                      for error in exc.errors(include_input=False, include_url=False)]
            raise AuditError("invalid_configuration", fields[0]["message"], fields[0]["field"],
                             extra={"fields": fields}) from exc
    if not target or not sensitive or not sensitive.strip():
        raise AuditError("missing_configuration", "Choose an outcome and at least one sensitive column.", "sensitive_columns")
    names = [item.strip() for item in sensitive.split(",")]
    if any(not item for item in names):
        raise AuditError("empty_sensitive_columns", "sensitive_columns cannot contain empty column names.", "sensitive_columns")
    if len(set(names)) != len(names):
        raise AuditError("duplicate_sensitive_columns", "sensitive_columns cannot contain duplicate column names.", "sensitive_columns")
    try:
        return legacy_config(target.strip(), names, domain), True
    except ValidationError as exc:
        raise AuditError("invalid_configuration", "Check legacy field lengths and the number of sensitive columns.",
                         "sensitive_columns") from exc


def safe_filename(file):
    return (file.filename or "audit.csv").replace("\\", "/").rsplit("/", 1)[-1][:256]


def required_snapshot(db, analysis_id):
    record = get_analysis(db, analysis_id)
    if not record:
        raise AuditError("audit_not_found", "This saved audit could not be found.", correction="Open Recent audits or run a new audit.", status=404)
    return read_snapshot(record)


def purge_pending(now):
    for key, item in list(pending_snapshots.items()):
        if item[0] <= now:
            del pending_snapshots[key]


def save_or_recover(db, snapshot, data, model):
    try:
        persist(db, snapshot, data, model)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.error("Local audit persistence failed for %s", snapshot["analysis_id"])
        now = monotonic()
        token = uuid4().hex
        with pending_lock:
            purge_pending(now)
            if len(pending_snapshots) >= 4:
                pending_snapshots.pop(next(iter(pending_snapshots)))
            pending_snapshots[token] = (
                now + 600, snapshot, data if snapshot["configuration"]["retain_source"] else None, model,
            )
        return {**snapshot, "persistence": {"saved": False, "recovery_token": token,
                                            "warning": "Audit completed, but could not be saved."}}
    return {**snapshot, "persistence": {"saved": True, "warning": None}}


@router.get("/health")
def health():
    return {"status": "ok", "version": "2.0.0"}


@router.get("/limits")
def limits():
    return {"upload_bytes": settings.PARITY_MAX_UPLOAD_BYTES, "max_rows": MAX_ROWS, "max_columns": MAX_COLUMNS,
            "profile_rows": PROFILE_ROWS, "source_hours": settings.PARITY_SOURCE_HOURS,
            "provider_available": bool(settings.PARITY_ENABLE_GROQ and settings.GROQ_MODEL and settings.GROQ_API_KEY)}


@router.get("/audit-configuration")
def configuration_schema():
    return AuditConfig.model_json_schema()


@router.post("/preview")
def preview(file: UploadFile = File(...)):
    return preview_csv(read_upload(file))


@router.post("/analyze", response_model=AuditSnapshot, response_model_exclude_unset=True)
def analyze(file: UploadFile = File(...), configuration: str | None = Form(None),
            target_column: str | None = Form(None), sensitive_columns: str | None = Form(None),
            domain: str = Form("general"), db: Session = Depends(get_db)):
    config, legacy = parse_config(configuration, target_column, sensitive_columns, domain)
    if not sync_slot.acquire(blocking=False):
        raise AuditError("audit_busy", "The synchronous audit slot is busy.", correction="Use a background job.", status=429)
    try:
        data = read_upload(file)
        snapshot, model = execute(data, safe_filename(file), config, legacy=legacy)
        return save_or_recover(db, snapshot, data, model)
    finally:
        sync_slot.release()


@router.post("/analyses/recover/{token}", response_model=AuditSnapshot, response_model_exclude_unset=True)
def recover(token: str, db: Session = Depends(get_db)):
    with pending_lock:
        purge_pending(monotonic())
        pending = pending_snapshots.pop(token, None)
    if pending is None:
        raise AuditError("recovery_expired", "The local retry expired.", correction="Keep the downloaded JSON or rerun the audit.", status=410)
    _, snapshot, data, model = pending
    saved = get_analysis(db, snapshot["analysis_id"])
    return read_snapshot(saved) if saved else save_or_recover(db, snapshot, data, model)


@router.post("/analysis-jobs", status_code=202)
def create_job(file: UploadFile = File(...), configuration: str = Form(...),
               idempotency_key: str = Header(...), db: Session = Depends(get_db)):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", idempotency_key):
        raise AuditError("idempotency_key", "Use a valid submission key.", "Idempotency-Key")
    config, _ = parse_config(configuration, None, None, "general")
    return view(enqueue(db, idempotency_key, safe_filename(file), read_upload(file), config))


@router.get("/analysis-jobs/{job_id}")
def job_status(job_id: str, db: Session = Depends(get_db)):
    job = db.get(AnalysisJob, job_id)
    if not job:
        raise AuditError("job_not_found", "The job could not be found.", status=404)
    return view(job)


@router.post("/analysis-jobs/{job_id}/cancel")
def cancel_job(job_id: str, db: Session = Depends(get_db)):
    job = cancel(db, job_id)
    if not job:
        raise AuditError("job_not_found", "The job could not be found.", status=404)
    return view(job)


@router.post("/analysis-jobs/{job_id}/recover", response_model=AuditSnapshot, response_model_exclude_unset=True)
def recover_job(job_id: str, db: Session = Depends(get_db)):
    return retry_save(db, job_id)


@router.get("/datasets")
def datasets():
    return {"datasets": get_dataset_catalog()}


@router.get("/analyses")
def analyses(limit: int = Query(20, ge=1, le=100), before: str | None = None, db: Session = Depends(get_db)):
    if before and not get_analysis(db, before):
        raise AuditError("history_cursor", "The history cursor has expired.", correction="Refresh Recent audits.")
    records = history(db, limit, before)
    return {"analyses": [summary(row) for row in records[:limit]],
            "next_cursor": records[limit - 1].analysis_id if len(records) > limit else None}


@router.get("/analyses/{analysis_id}", response_model=AuditSnapshot | HistoricalSnapshot, response_model_exclude_unset=True)
def detail(analysis_id: str, db: Session = Depends(get_db)):
    return required_snapshot(db, analysis_id)


@router.delete("/analyses/{analysis_id}", status_code=204)
def delete_audit(analysis_id: str, db: Session = Depends(get_db)):
    record = get_analysis(db, analysis_id)
    if not record:
        raise AuditError("audit_not_found", "This saved audit could not be found.", status=404)
    db.execute(delete(AnalysisJob).where(AnalysisJob.analysis_id == analysis_id))
    db.delete(record)
    db.commit()
    return Response(status_code=204)


def report_response(snapshot, format):
    report = {**snapshot, "exported_at": iso(utc_now())}
    report["persistence"] = {key: value for key, value in report.get("persistence", {}).items() if key not in {"recovery_token", "recovery_job_id"}}
    filename = "parity-audit-" + snapshot["analysis_id"]
    if format == "json":
        return JSONResponse(report, headers={"Content-Disposition": f'attachment; filename="{filename}.json"'})
    try:
        content = generate_pdf_report(report)
        if not content.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF signature")
    except Exception as exc:
        logger.error("PDF rendering failed for %s", snapshot["analysis_id"])
        raise AuditError("pdf_rendering", "The PDF could not be rendered.", correction="Download the JSON snapshot.", status=500) from exc
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'})


@router.get("/analyses/{analysis_id}/explanations", response_model=list[Explanation], response_model_exclude_unset=True)
def explanation_versions(analysis_id: str, db: Session = Depends(get_db)):
    snapshot = required_snapshot(db, analysis_id)
    if not snapshot.get("configuration"):
        return []
    newest = db.scalars(select(AuditExplanation).where(AuditExplanation.analysis_id == analysis_id)
                        .order_by(AuditExplanation.version.desc()).limit(20)).all()
    original = snapshot["results"].get("explanation")
    versions = [decode(row.payload) for row in newest if row.payload]
    return [item for item in [original, *versions] if item is not None]


@router.post("/analyses/{analysis_id}/explanations", status_code=201, response_model=Explanation)
def add_explanation(analysis_id: str, db: Session = Depends(get_db)):
    snapshot = required_snapshot(db, analysis_id)
    if not snapshot.get("configuration") or not settings.PARITY_ENABLE_GROQ:
        raise AuditError("explanation_unavailable", "Provider enrichment is unavailable for this audit.", status=409)
    versioned = explanation(snapshot["results"])
    # Take the lock after calling the optional provider.
    db.rollback()
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    required_snapshot(db, analysis_id)
    latest = db.scalar(select(func.max(AuditExplanation.version)).where(AuditExplanation.analysis_id == analysis_id))
    if latest and latest >= 21:
        raise AuditError("explanation_limit", "This audit already has 20 optional explanation versions.", status=429)
    versioned["version"] = max(1, latest or 1) + 1
    db.add(AuditExplanation(analysis_id=analysis_id, version=versioned["version"], payload=encode(versioned)))
    db.commit()
    return versioned


@router.get("/analyses/{analysis_id}/report")
def report(analysis_id: str, format: Literal["pdf", "json"] = "pdf", explanation_version: int = Query(1, ge=1),
           db: Session = Depends(get_db)):
    snapshot = required_snapshot(db, analysis_id)
    if explanation_version != 1:
        selected = db.get(AuditExplanation, (analysis_id, explanation_version))
        if selected is None:
            raise AuditError("explanation_not_found", "That explanation version could not be found.", status=404)
        snapshot["results"] = {**snapshot["results"], "explanation": decode(selected.payload)}
    return report_response(snapshot, format)


@router.post("/export-report")
def legacy_report(file: UploadFile = File(...), configuration: str | None = Form(None),
                  target_column: str | None = Form(None), sensitive_columns: str | None = Form(None),
                  domain: str = Form("general")):
    config, legacy = parse_config(configuration, target_column, sensitive_columns, domain)
    if not sync_slot.acquire(blocking=False):
        raise AuditError("audit_busy", "The synchronous audit slot is busy.", status=429)
    try:
        snapshot, _ = execute(read_upload(file), safe_filename(file), config, legacy=legacy)
        return report_response(snapshot, "pdf")
    finally:
        sync_slot.release()


def scenario_source(db, analysis_id):
    snapshot = required_snapshot(db, analysis_id)
    source = get_source(db, analysis_id)
    if not snapshot.get("configuration") or source is None:
        raise AuditError("source_unavailable", "The original scenario source is missing or expired.",
                         correction="Reattach the same CSV for an outcomes or decisions audit, or run a new baseline.", status=410)
    return snapshot, source


@router.get("/analyses/{analysis_id}/scenario-options")
def scenario_options(analysis_id: str, db: Session = Depends(get_db)):
    snapshot, source = scenario_source(db, analysis_id)
    return candidates(snapshot, source)


@router.put("/analyses/{analysis_id}/source")
def reattach_source(analysis_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    snapshot = required_snapshot(db, analysis_id)
    config = snapshot.get("configuration")
    if not config or not settings.PARITY_SOURCE_HOURS or config["mode"] == "baseline":
        raise AuditError("reattachment_unavailable", "Source reattachment is unavailable for this audit.",
                         correction="Run a new audit and select temporary scenario retention.", status=409)
    data = read_upload(file)
    if sha256(data).hexdigest() != snapshot["input_fingerprint"]:
        raise AuditError("fingerprint_mismatch", "The file differs from the original audited input.", "file", status=409)
    store_source(db, analysis_id, data)
    db.commit()
    return {"attached": True}


@router.delete("/analyses/{analysis_id}/source", status_code=204)
def remove_source(analysis_id: str, db: Session = Depends(get_db)):
    required_snapshot(db, analysis_id)
    db.execute(delete(AuditSource).where(AuditSource.analysis_id == analysis_id))
    db.commit()
    return Response(status_code=204)


@router.get("/analyses/{analysis_id}/scenarios")
def scenario_history(analysis_id: str, db: Session = Depends(get_db)):
    required_snapshot(db, analysis_id)
    records = db.scalars(select(Scenario).where(Scenario.analysis_id == analysis_id)
                         .order_by(Scenario.created_at.desc(), Scenario.scenario_id.desc()).limit(50)).all()
    return {"scenarios": [decode(record.snapshot_json) for record in records]}


@router.post("/analyses/{analysis_id}/scenarios", status_code=201)
def scenario_analysis(analysis_id: str, configuration: ScenarioConfig, db: Session = Depends(get_db)):
    snapshot, source = scenario_source(db, analysis_id)
    result = run_scenario(snapshot, source, configuration)
    saved = save_scenario(db, analysis_id, result)
    db.commit()
    return saved


@router.post("/whatif")
def legacy_what_if(file: UploadFile = File(...), target_column: str = Form(...), sensitive_columns: str = Form(...),
                   changed_feature: str = Form(...), original_value: str = Form(...), new_value: str = Form(...)):
    from datetime import timedelta
    from types import SimpleNamespace

    config, legacy = parse_config(None, target_column, sensitive_columns, "general")
    config = config.model_copy(update={"retain_source": True})
    if not sync_slot.acquire(blocking=False):
        raise AuditError("audit_busy", "The synchronous audit slot is busy.", status=429)
    try:
        data = read_upload(file)
        snapshot, model = execute(data, safe_filename(file), config, legacy=legacy)
        source = SimpleNamespace(data=data, model=model, expires_at=utc_now() + timedelta(minutes=1))
        change = ScenarioConfig(kind="replace", column=changed_feature, original_value=original_value, new_value=new_value)
        return run_scenario(snapshot, source, change)
    finally:
        sync_slot.release()
