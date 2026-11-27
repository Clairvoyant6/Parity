import json

import pytest


def upload(client, data, config, filename="sample.CSV", route="/api/analyze"):
    return client.post(route, data={"configuration": json.dumps(config)}, files={"file": (filename, data, "text/csv")})


@pytest.mark.parametrize(("value", "code"), [
    ("sensitive,,feature", "empty_sensitive_columns"),
    ("sensitive,sensitive", "duplicate_sensitive_columns"),
    ("sensitive,missing", "missing_columns"),
])
def test_legacy_sensitive_validation(client, value, code):
    response = client.post("/api/analyze", data={"target_column": "target", "sensitive_columns": value},
                           files={"file": ("sample.csv", b"target,sensitive,feature\n1,A,10\n0,B,20\n")})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == code
    assert response.headers["X-Request-ID"] == response.json()["detail"]["request_id"]


def test_bom_quoted_headers_labels_and_unknown_groups(client):
    data = '\ufefflabel,"Area, region",id\r\ncleared,East,001\r\nheld,West,002\r\nheld,,003\r\n,,004\r\n'.encode()
    preview = client.post("/api/preview", files={"file": ("UPPER.CSV", data)}).json()
    assert preview["columns"] == ["label", "Area, region", "id"]
    assert preview["preview"][0]["id"] == "001"
    assert preview["profiles"]["id"]["type"] == "categorical"
    config = {"mode": "outcomes", "outcome_column": "label", "positive_label": "held",
              "event_name": "Held for review", "sensitive_columns": ["Area, region"], "unknown_groups": "include"}
    audit = upload(client, data, config).json()
    assert audit["configuration"]["positive_label"] == "held"
    assert set(audit["results"]["attributes"][0]["groups"]) == {"East", "West", "Unknown (missing)"}
    assert audit["results"]["population"]["exclusions"]["missing_outcome"] == 1
    assert audit["results"]["accuracy"]["value"] is None


@pytest.mark.parametrize(("data", "status", "code"), [
    (b"one, one\n0,1", 400, "duplicate_headers"),
    (b"a,b\n", 400, "empty_csv"),
    (b"a,b\n1,2,3", 400, "csv_row_width"),
    (b"a,b\n\xff,4", 400, "csv_encoding"),
])
def test_csv_contract(client, data, status, code):
    response = client.post("/api/preview", files={"file": ("file.csv", data)})
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def test_role_overlap_and_insufficient_split(client):
    base = {"mode": "baseline", "outcome_column": "label", "positive_label": "1", "event_name": "Completed",
            "sensitive_columns": ["region"], "feature_columns": ["feature"]}
    data = b"label,region,feature\n1,A,4\n0,B,8\n0,A,3\n"
    assert upload(client, data, base).json()["detail"]["code"] == "split_class_support"
    conflict = {**base, "feature_columns": ["label"]}
    assert upload(client, data, conflict).json()["detail"]["code"] == "overlapping_roles"


def test_scores_keep_unpaired_decisions_and_apply_inclusive_cutoff(client):
    config = {"mode": "decisions", "score_column": "score", "score_threshold": 0.5, "event_name": "Flagged",
              "outcome_column": "truth", "positive_label": "yes", "sensitive_columns": ["region"]}
    data = b"truth,score,region\nyes,0.5,A\nno,0.2,A\n,0.7,B\n,0.2,B\n"
    result = upload(client, data, config).json()["results"]
    assert result["population"]["missing_truth_pairs"] == 2
    assert result["accuracy"]["denominator"] == 2
    groups = result["attributes"][0]["groups"]
    assert groups["A"]["rates"]["selection_rate"]["numerator"] == 1
    assert groups["B"]["rates"]["selection_rate"]["denominator"] == 2
    assert groups["B"]["rates"]["tpr"]["value"] is None
    assert upload(client, data.replace(b"0.7", b"Infinity"), config).json()["detail"]["code"] == "invalid_scores"


def test_preview_sampling_and_request_limit(client, monkeypatch):
    from app.core.config import settings

    check = client.post("/api/preview", files={"file": ("large.csv", b"a,b\n" + b"1,2\n" * 1001)})
    assert check.json()["shape"]["rows"] is None
    assert check.json()["profiled_rows"] == 1000
    monkeypatch.setattr(settings, "PARITY_MAX_UPLOAD_BYTES", 1024)
    over = client.post("/api/preview", files={"file": ("large.csv", b"a,b\n" + b"1,2\n" * 400)})
    assert over.status_code == 413
