from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import joblib

from app.models.analysis import utc_now
from app.services.analysis_repository import SNAPSHOT_VERSION, iso
from app.services.bias_engine import run_audit
from app.services.csv_input import inspect_csv
from app.services.dataset_catalog import audit_provenance
from app.services.explanation_service import deterministic_explanation


def execute(data, filename, config, *, legacy=False, progress=lambda stage: None):
    progress("validating")
    frame, _ = inspect_csv(data)
    results, fitted = run_audit(frame, config, legacy=legacy, progress=progress)
    progress("explaining")
    results["explanation"] = deterministic_explanation(results, "provider_not_requested")
    fingerprint = sha256(data).hexdigest()
    options = config.model_dump(mode="json")
    if legacy:
        options["feature_columns"] = results["features"]
        options["positive_label"] = "1"
    snapshot = {
        "status": "success", "snapshot_version": SNAPSHOT_VERSION, "analysis_id": uuid4().hex,
        "created_at": iso(utc_now()), "input_fingerprint": fingerprint,
        "filename": filename, "configuration": options, "domain": config.domain,
        "target_column": config.outcome_column or config.prediction_column or config.score_column,
        "sensitive_columns": config.sensitive_columns, "results": results,
        "provenance": audit_provenance(filename, fingerprint),
    }
    model = None
    if fitted is not None and config.retain_source:
        buffer = BytesIO()
        joblib.dump(fitted, buffer, compress=3)
        model = buffer.getvalue()
    return snapshot, model
