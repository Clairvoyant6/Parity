from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from app.core.errors import AuditError
from app.services.csv_input import inspect_csv

ROOT = Path(__file__).resolve().parents[3]
COMPAS_URL = "https://github.com/propublica/compas-analysis/tree/bafff5da3f2e45eca6c2d5055faad269defd135a"
COMPAS_METHOD = "https://www.propublica.org/article/how-we-analyzed-the-compas-recidivism-algorithm"

# Names describe the bundled teaching files. Upstream identity is asserted only when verified.
DEFINITIONS = [
    ("adult-income", "Adult Income Example", "hiring", "income_over_50k", ["sex", "race"], "Income over 50,000", "neutral"),
    ("compas-scores-two-years", "COMPAS Score Audit", "criminal_justice", "two_year_recid", ["race", "sex"], "Flagged at medium or high risk", "adverse"),
    ("german-credit", "Credit Approval Example", "lending", "approved", ["age_group", "foreign_worker"], "Approved for credit", "favorable"),
    ("heart-disease", "Heart Disease Risk Example", "healthcare", "high_risk", ["sex", "age"], "Flagged as high risk", "neutral"),
    ("student-performance", "Student Performance Example", "education", "passed", ["socioeconomic_status"], "Passed", "favorable"),
    ("resume-screening", "Resume Screening Example", "hiring", "interviewed", ["gender", "ethnicity"], "Invited to interview", "favorable"),
    ("mortgage-approval", "Mortgage Approval Example", "lending", "approved", ["race", "age_band"], "Approved for a mortgage", "favorable"),
    ("sepsis-triage", "Sepsis Triage Example", "healthcare", "high_priority", ["sex", "race", "insurance_type"], "Assigned high priority", "neutral"),
    ("scholarship-awards", "Scholarship Awards Example", "education", "awarded", ["first_gen", "income_band"], "Awarded a scholarship", "favorable"),
    ("fraud-review", "Fraud Review Example", "general", "manual_review", ["region", "language_group"], "Referred for manual review", "adverse"),
]
CATALOGUE_FILES = {f"{entry[0]}.csv" for entry in DEFINITIONS}


def dataset_path(filename):
    if filename not in CATALOGUE_FILES:
        return None
    source = ROOT / "public" / "datasets"
    deployed = ROOT / "dist" / "datasets"
    candidate = (source if source.is_dir() else deployed) / filename
    return candidate if candidate.is_file() else None


@lru_cache(maxsize=32)
def profile_file(path, modified_ns, size):
    data = path.read_bytes()
    frame, _ = inspect_csv(data)
    return frame.columns.tolist(), len(frame), int(frame.duplicated().sum()), sha256(data).hexdigest()


def get_dataset_catalog():
    catalog = []
    for key, name, domain, target, protected, event, direction in DEFINITIONS:
        filename = f"{key}.csv"
        path = dataset_path(filename)
        if path is None:
            continue
        try:
            info = path.stat()
            columns, rows, repeats, digest = profile_file(path, info.st_mtime_ns, info.st_size)
        except (AuditError, OSError):
            continue
        if not {target, *protected} <= set(columns):
            continue
        compas = key == "compas-scores-two-years"
        bands = {"age": [30, 45, 60, 75]} if key == "heart-disease" else {}
        catalog.append({
            "dataset_id": key, "name": name, "filename": filename, "domain": domain,
            "description": "Published COMPAS scores with two-year observed recidivism in the filtered teaching cohort."
                           if compas else f"Bundled teaching example for reviewing {event.lower()} by group.",
            "download_url": f"/datasets/{filename}", "available_columns": columns,
            "suggested_target_column": target, "suggested_sensitive_columns": protected,
            "suggested_event_name": event, "suggested_event_direction": direction, "suggested_positive_label": "1",
            "suggested_mode": "decisions" if compas else "outcomes",
            "suggested_score_column": "decile_score" if compas else None,
            "suggested_score_threshold": 5 if compas else None, "suggested_group_bands": bands,
            "metadata": {"format": "csv", "version": "parity-compas-1" if compas else "parity-teaching-1",
                         "source": COMPAS_URL if compas else None, "methodology": COMPAS_METHOD if compas else None,
                         "redistribution": "Upstream redistribution terms unverified. Included for local review only."
                                           if compas else "Provenance and redistribution terms are unverified.",
                         "row_grain": "Published assessment record" if compas else "One row per record in the teaching file",
                         "cohort": ("Screening within ±30 days of arrest, known matching charge and recidivism status, "
                                    "valid decile 1–10, and complete race, sex and two-year result.") if compas else None,
                         "outcome_meaning": "Source indicator for new arrest within two years (1)" if compas else event + " (1)",
                         "transformation": "Cohort filter and four-column projection; identifiers and dates removed."
                                           if compas else "Existing bundled columns and rows.",
                         "checksum_sha256": digest, "row_count": rows, "column_count": len(columns),
                         "duplicate_value_rows": repeats, "columns": columns},
        })
    return catalog


def audit_provenance(filename, fingerprint):
    for item in get_dataset_catalog():
        if item["filename"] == filename and item["metadata"]["checksum_sha256"] == fingerprint:
            return {"kind": "teaching dataset", **item["metadata"]}
    return {"kind": "user-provided CSV", "source": None}
