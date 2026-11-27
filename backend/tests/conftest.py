import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app.core import database
    from main import app
    import main

    url = make_url(f"sqlite:///{tmp_path / 'audit.db'}")
    engine = database.make_engine(url)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "url", url)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(main.Worker, "start", lambda _self: None)
    monkeypatch.setattr(main.Worker, "stop", lambda _self: None)
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
    engine.dispose()


@pytest.fixture
def golden():
    records = ["label,decision,region"]
    for name, counts in [("A", (6, 2, 8, 4)), ("B", (3, 1, 9, 7))]:
        for (truth, decision), n in zip(((1, 1), (0, 1), (0, 0), (1, 0)), counts):
            records.extend([f"{truth},{decision},{name}"] * n)
    return "\n".join(records).encode()


@pytest.fixture
def decision_config():
    return {"mode": "decisions", "outcome_column": "label", "prediction_column": "decision",
            "positive_label": "1", "decision_positive_label": "1", "event_name": "Referred for review",
            "event_direction": "adverse", "sensitive_columns": ["region"]}
