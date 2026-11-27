from io import BytesIO

from pypdf import PdfReader
from sqlalchemy.exc import OperationalError

from test_analysis_validation import upload


def test_saved_pdf_json_and_history_share_original_snapshot(client, golden, decision_config, monkeypatch):
    first = upload(client, golden, decision_config)
    assert first.status_code == 200, first.text
    audit = first.json()
    other = upload(client, golden, decision_config).json()
    assert audit["analysis_id"] != other["analysis_id"]
    assert client.get("/api/analyses?limit=1").json()["next_cursor"] == other["analysis_id"]
    assert client.get(f"/api/analyses?limit=1&before={other['analysis_id']}").json()["analyses"][0]["analysis_id"] == audit["analysis_id"]

    def disabled(*_args, **_kwargs):
        raise AssertionError("A saved download must not recompute the audit")

    monkeypatch.setattr("app.api.routes.execute", disabled)
    path = "/api/analyses/" + audit["analysis_id"]
    latest = client.get(path).json()
    downloaded = client.get(path + "/report?format=json").json()
    assert latest["results"] == downloaded["results"] == audit["results"]
    assert downloaded["created_at"] == audit["created_at"]
    assert downloaded["exported_at"] >= downloaded["created_at"]
    assert downloaded["analysis_id"] == audit["analysis_id"]
    pdf = client.get(path + "/report")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    text = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert audit["analysis_id"] in text
    assert "8/20 (40.0%)" in text
    assert "4/20 (20.0%)" in text
    assert "0.500" in text
    assert "20.0 pp" in text
    assert "26/40 (65.0%)" in text


def test_pdf_handles_long_group_tables_and_literal_unicode(client, monkeypatch):
    class_labels = [f"Groupe français & <{i}> 上海" for i in range(24)]
    data = (f"label,region\n" + "\n".join(f"{i%2},{name}" for i, name in enumerate(class_labels))).encode()
    config = {"mode": "outcomes", "outcome_column": "label", "event_name": "Décision <exacte>",
              "positive_label": "1", "sensitive_columns": ["region"], "bootstrap_samples": 0}
    audit = upload(client, data, config).json()
    path = f"/api/analyses/{audit['analysis_id']}/report"
    pdf = client.get(path)
    assert pdf.status_code == 200, pdf.text[:150] if not pdf.is_success else ""
    pages = PdfReader(BytesIO(pdf.content)).pages
    assert len(pages) > 1
    text = " ".join(page.extract_text() for page in pages)
    assert "Décision <exacte>" in text
    assert all(label in text.replace("\n", " ") for label in ["Groupe français", "<23>"])
    assert sum("Precision" in page.extract_text() for page in pages) >= 2

    monkeypatch.setattr("app.api.routes.generate_pdf_report", lambda _audit: b"<html>problem</html>")
    failed = client.get(path)
    assert failed.headers["Content-Type"].startswith("application/json")
    assert failed.json()["detail"]["code"] == "pdf_rendering"


def test_unsaved_retries_without_fitting_again(client, golden, decision_config, monkeypatch):
    from app.api import routes

    store = routes.persist
    def unavailable(*_args):
        raise OperationalError("private statement", {}, RuntimeError("database unavailable"))
    monkeypatch.setattr(routes, "persist", unavailable)
    result = upload(client, golden, decision_config).json()
    assert result["persistence"]["saved"] is False
    assert "private" not in result["persistence"]["warning"]
    assert client.get(f"/api/analyses/{result['analysis_id']}").status_code == 404
    monkeypatch.setattr(routes, "persist", store)
    token = result["persistence"]["recovery_token"]
    saved = client.post(f"/api/analyses/recover/{token}").json()
    assert saved["persistence"]["saved"] and saved["analysis_id"] == result["analysis_id"]
    assert client.post(f"/api/analyses/recover/{token}").status_code == 410
