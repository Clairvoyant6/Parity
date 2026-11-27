import hashlib

EXPECTED = {"adult-income", "compas-scores-two-years", "fraud-review", "german-credit", "heart-disease",
            "mortgage-approval", "resume-screening", "scholarship-awards", "sepsis-triage", "student-performance"}


def test_catalog_downloads_and_preview_headers_agree(client):
    datasets = client.get("/api/datasets").json()["datasets"]
    assert {item["dataset_id"] for item in datasets} == EXPECTED
    for item in datasets:
        download = client.get(item["download_url"])
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("text/csv")
        assert hashlib.sha256(download.content).hexdigest() == item["metadata"]["checksum_sha256"]
        preview = client.post("/api/preview", files={"file": (item["filename"], download.content)})
        assert preview.status_code == 200
        assert item["available_columns"] == preview.json()["columns"]
        assert item["suggested_target_column"] in item["available_columns"]
        assert set(item["suggested_sensitive_columns"]) <= set(item["available_columns"])
    assert client.get("/datasets/missing.csv").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/missing").headers["content-type"].startswith("application/json")


def test_demo_presets_produce_audits(client):
    from test_analysis_validation import upload
    for item in client.get("/api/datasets").json()["datasets"]:
        data = client.get(item["download_url"]).content
        config = {
            "mode": item["suggested_mode"], "outcome_column": item["suggested_target_column"],
            "score_column": item["suggested_score_column"], "score_threshold": item["suggested_score_threshold"],
            "sensitive_columns": item["suggested_sensitive_columns"], "positive_label": item["suggested_positive_label"],
            "event_name": item["suggested_event_name"], "event_direction": item["suggested_event_direction"],
            "group_bands": item["suggested_group_bands"],
        }
        response = upload(client, data, config, filename=item["filename"])
        assert response.status_code == 200, (item["filename"], response.text)
        snapshot = response.json()
        assert snapshot["provenance"]["checksum_sha256"] == item["metadata"]["checksum_sha256"]
        assert snapshot["results"]["population"]["input_rows"] == item["metadata"]["row_count"]
