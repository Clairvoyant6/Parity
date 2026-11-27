from test_analysis_validation import upload
from test_audit_metrics import baseline_config, baseline_rows


def test_numeric_scenario_and_immutable_outcome(client):
    config = {**baseline_config(), "retain_source": True}
    audit = upload(client, baseline_rows(), config).json()
    path = f"/api/analyses/{audit['analysis_id']}"
    profile = client.get(path + "/scenario-options").json()
    assert next(col for col in profile["columns"] if col["column"] == "quantity")["type"] == "numeric"

    def scenario(column, before, after):
        return client.post(path + "/scenarios", json={"kind": "replace", "column": column,
                          "original_value": before, "new_value": after})

    quantity = scenario("quantity", "0", "1")
    assert quantity.status_code == 201, quantity.text
    assert quantity.json()["rows_changed"] == 8
    assert quantity.json()["evaluation_rows"] == 12
    assert scenario("quantity", "99", "1").json()["impact"] == "NO_MATCH"
    same = scenario("quantity", "0", "0.0").json()
    assert same["impact"] == "UNCHANGED" and same["rows_changed"] == 0
    assert scenario("label", "2", "1").json()["detail"]["code"] == "immutable_column"
    assert len(client.get(path + "/scenarios").json()["scenarios"]) == 3
    assert client.delete(path + "/source").status_code == 204
    assert client.get(path + "/scenario-options").status_code == 410
    assert client.get(path + "/report?format=json").status_code == 200


def test_reattach_and_regroup_original_rows(client, golden, decision_config):
    audit = upload(client, golden, decision_config).json()
    path = f"/api/analyses/{audit['analysis_id']}"
    different = client.put(path + "/source", files={"file": ("sample.csv", golden + b"\n")})
    assert different.status_code == 409
    same = client.put(path + "/source", files={"file": ("sample.csv", golden)})
    assert same.status_code == 200
    regroup = client.post(path + "/scenarios", json={"kind": "replace", "column": "region",
                           "original_value": "A", "new_value": "B"}).json()
    assert regroup["kind"] == "regrouping"
    assert regroup["rows_changed"] == 20
    assert regroup["predictions_changed"] == 0
    assert regroup["modified_attributes"][0]["reference_group"] == "A"
