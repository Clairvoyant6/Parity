import shutil
import sqlite3
from datetime import timedelta

from sqlalchemy import select

from test_analysis_validation import upload


def test_additive_migration_retains_legacy_records(tmp_path, monkeypatch):
    from app.core import database
    from app.services.analysis_repository import get_analysis, read_snapshot
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker

    old = tmp_path / "old.db"
    original_result = '{"bias_risk_score":65,"model_accuracy":0.6}'
    with sqlite3.connect(old) as conn:
        conn.executescript("""
            CREATE TABLE analyses (
                id INTEGER PRIMARY KEY, analysis_id VARCHAR(64) NOT NULL UNIQUE,
                filename VARCHAR NOT NULL, target_column VARCHAR NOT NULL, sensitive_columns_json TEXT NOT NULL,
                domain VARCHAR NOT NULL, bias_risk_score FLOAT, metrics_json TEXT NOT NULL,
                explanation TEXT, created_at DATETIME NOT NULL
            );
        """)
        conn.execute("INSERT INTO analyses VALUES (1,?,?,?,?,?,?,?,?,?)",
                     ("legacy-id", "sample.csv", "label", '["region"]', "general", 65, original_result,
                      "Historical text", "2024-01-02 12:00:00"))
    staged = tmp_path / "copy.db"
    shutil.copy2(old, staged)
    url = make_url(f"sqlite:///{staged}")
    engine = database.make_engine(url)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "url", url)
    database.initialize_database()
    with sessionmaker(bind=engine)() as session:
        saved = read_snapshot(get_analysis(session, "legacy-id"))
        assert saved["results"] == {"bias_risk_score": 65, "model_accuracy": 0.6}
        assert saved["created_at"] == "2024-01-02T12:00:00+00:00"
        assert saved["snapshot_version"] == 1 and saved["provenance"] is None
    engine.dispose()
    with sqlite3.connect(old) as conn:
        assert "snapshot_version" not in [item[1] for item in conn.execute("PRAGMA table_info(analyses)")]
        assert conn.execute("SELECT metrics_json FROM analyses").fetchone()[0] == original_result


def test_job_cancellation_idempotency_and_expired_lease(client, golden, decision_config, monkeypatch):
    from app.core import database
    from app.models.analysis import Analysis, AnalysisJob, utc_now
    from app.services import jobs

    monkeypatch.setattr(jobs, "SessionLocal", database.SessionLocal)

    def enqueue(key, patch=None):
        import json
        return client.post("/api/analysis-jobs", headers={"Idempotency-Key": key},
                           data={"configuration": json.dumps({**decision_config, **(patch or {})})},
                           files={"file": ("same.csv", golden)})

    cancelled = enqueue("cancel", {}).json()
    url = f"/api/analysis-jobs/{cancelled['job_id']}"
    assert client.post(url + "/cancel").json()["state"] == "cancelled"
    assert client.post(url + "/cancel").json()["state"] == "cancelled"
    assert enqueue("cancel").json()["job_id"] == cancelled["job_id"]
    assert enqueue("cancel", {"event_name": "Different"}).status_code == 409
    assert jobs.claim() is None

    job = enqueue("lease").json()
    ident, attempt = jobs.claim()
    assert ident == job["job_id"] and attempt == 1
    with database.SessionLocal.begin() as db:
        row = db.get(AnalysisJob, ident)
        row.lease_until = utc_now() - timedelta(seconds=1)
    assert jobs.claim() == (ident, 2)
    jobs.perform(ident, 1)
    jobs.perform(ident, 2)
    with database.SessionLocal() as db:
        results = db.scalars(select(Analysis)).all()
        assert len(results) == 1
        assert db.get(AnalysisJob, ident).state == "succeeded"
        assert db.get(AnalysisJob, ident).upload is None
        assert db.get(AnalysisJob, cancelled["job_id"]).upload is None

    attempt = enqueue("cancel-running").json()
    ident, number = jobs.claim()
    assert ident == attempt["job_id"]
    assert client.post(f"/api/analysis-jobs/{ident}/cancel").json()["state"] == "cancel-requested"
    jobs.perform(ident, number)
    assert client.get(f"/api/analysis-jobs/{ident}").json()["state"] == "cancelled"


def test_background_completed_snapshot_can_retry_saving(client, golden, decision_config, monkeypatch):
    import json
    from sqlalchemy.exc import OperationalError
    from app.core import database
    from app.services import jobs

    monkeypatch.setattr(jobs, "SessionLocal", database.SessionLocal)
    save = jobs.persist

    def unavailable(*_args):
        raise OperationalError("private statement", {}, RuntimeError("database temporarily unavailable"))

    monkeypatch.setattr(jobs, "persist", unavailable)
    response = client.post("/api/analysis-jobs", headers={"Idempotency-Key": "recover"},
                           data={"configuration": json.dumps(decision_config)},
                           files={"file": ("same.csv", golden)})
    assert response.status_code == 202
    ident, attempt = jobs.claim()
    jobs.perform(ident, attempt)
    path = f"/api/analysis-jobs/{ident}"
    unsaved = client.get(path).json()
    assert unsaved["state"] == "completed-unsaved" and not unsaved["audit"]["persistence"]["saved"]
    audit_id = unsaved["analysis_id"]
    assert client.get(f"/api/analyses/{audit_id}").status_code == 404
    monkeypatch.setattr(jobs, "persist", save)
    saved = client.post(path + "/recover").json()
    assert saved["persistence"]["saved"] and saved["analysis_id"] == audit_id
    assert saved["results"] == unsaved["audit"]["results"]
    assert client.post(path + "/recover").json()["analysis_id"] == audit_id
    assert client.delete(f"/api/analyses/{audit_id}").status_code == 204
    assert client.get(path).status_code == 404


def test_default_retention_keeps_no_raw_upload(client, golden, decision_config):
    from app.core import database
    from app.models.analysis import AuditSource

    saved = upload(client, golden, decision_config).json()
    key = saved["analysis_id"]
    with database.SessionLocal() as db:
        assert db.get(AuditSource, key) is None
    assert client.delete(f"/api/analyses/{key}").status_code == 204
    assert client.get(f"/api/analyses/{key}/report").status_code == 404
