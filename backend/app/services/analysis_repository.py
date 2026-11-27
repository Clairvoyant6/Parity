import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, delete, or_, select

from app.core.config import settings
from app.models.analysis import Analysis, AuditSource, Scenario, utc_now

SNAPSHOT_VERSION = 2


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def decode(value, default=None):
    try:
        return json.loads(value, parse_constant=lambda _: None) if value else default
    except (ValueError, TypeError):
        return default


def iso(value):
    return value.replace(tzinfo=UTC).isoformat() if value else None


def persist(db, snapshot, data=None, model=None):
    details = snapshot["results"]
    config = snapshot["configuration"]
    record = Analysis(
        analysis_id=snapshot["analysis_id"], filename=snapshot["filename"],
        target_column=config["outcome_column"] or config["prediction_column"] or config["score_column"],
        sensitive_columns_json=encode(config["sensitive_columns"]), domain=config["domain"],
        bias_risk_score=details.get("bias_risk_score"),
        explanation=(details.get("explanation") or {}).get("text"),
        metrics_json=encode(snapshot), created_at=datetime.fromisoformat(snapshot["created_at"]).replace(tzinfo=None),
        snapshot_version=SNAPSHOT_VERSION, input_fingerprint=snapshot["input_fingerprint"],
    )
    db.add(record)
    db.flush()
    if data is not None and config["retain_source"] and settings.PARITY_SOURCE_HOURS:
        store_source(db, record.analysis_id, data, model)
    return record


def store_source(db, analysis_id, data, model=None):
    expires = utc_now() + timedelta(hours=settings.PARITY_SOURCE_HOURS)
    db.merge(AuditSource(analysis_id=analysis_id, data=data, model=model, expires_at=expires))


def get_source(db, analysis_id):
    source = db.get(AuditSource, analysis_id)
    return source if source is not None and source.expires_at > utc_now() else None


def purge_expired(db):
    db.execute(delete(AuditSource).where(AuditSource.expires_at <= utc_now()))


def get_analysis(db, analysis_id):
    return db.scalar(select(Analysis).where(Analysis.analysis_id == analysis_id))


def summary(record):
    payload = decode(record.metrics_json, {}) if record.snapshot_version == SNAPSHOT_VERSION else {}
    config = (payload.get("configuration") or {}) if isinstance(payload, dict) else {}
    return {"analysis_id": record.analysis_id, "filename": record.filename, "target_column": record.target_column,
            "sensitive_columns": decode(record.sensitive_columns_json, []), "domain": record.domain,
            "bias_risk_score": record.bias_risk_score, "created_at": iso(record.created_at),
            "snapshot_version": record.snapshot_version or 1, "mode": config.get("mode"), "event_name": config.get("event_name")}


def read_snapshot(record):
    payload = decode(record.metrics_json, {})
    if record.snapshot_version == SNAPSHOT_VERSION and isinstance(payload, dict) and payload.get("configuration"):
        return {**payload, "persistence": {"saved": True, "warning": None}}
    return {**summary(record), "status": "success", "results": payload if isinstance(payload, dict) else {},
            "configuration": None, "input_fingerprint": None, "provenance": None, "explanation": record.explanation,
            "legacy_note": "Historical audit. Its original values are retained. Evaluation and metric provenance are unavailable.",
            "persistence": {"saved": True, "warning": None}}


def history(db, limit, before=None):
    cursor = get_analysis(db, before) if before else None
    query = select(Analysis)
    if cursor:
        query = query.where(or_(Analysis.created_at < cursor.created_at,
                               and_(Analysis.created_at == cursor.created_at, Analysis.analysis_id < cursor.analysis_id)))
    return db.scalars(query.order_by(Analysis.created_at.desc(), Analysis.analysis_id.desc()).limit(limit + 1)).all()


def save_scenario(db, analysis_id, payload):
    scenario_id = uuid4().hex
    now = utc_now()
    value = {**payload, "scenario_id": scenario_id, "analysis_id": analysis_id, "created_at": iso(now)}
    db.add(Scenario(scenario_id=scenario_id, analysis_id=analysis_id, created_at=now, snapshot_json=encode(value)))
    return value
