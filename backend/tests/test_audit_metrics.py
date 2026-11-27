import numpy as np
import pandas as pd
import pytest
from fairlearn.metrics import demographic_parity_difference, demographic_parity_ratio, equalized_odds_difference

from test_analysis_validation import upload


def test_golden_fixture_computes_real_metrics_without_fit(client, golden, decision_config, monkeypatch):
    def disabled(*_args, **_kwargs):
        raise AssertionError("The supplied decision path does not fit models")
    monkeypatch.setattr("app.services.bias_engine.train_model", disabled)
    response = upload(client, golden, decision_config)
    assert response.status_code == 200, response.text
    metrics = response.json()["results"]
    values = {key: entry["value"] for key, entry in metrics["summary"].items()}
    assert values == pytest.approx({"selection_gap": .20, "selection_ratio": .50, "equalized_odds": .30, "precision_gap": 0})
    group = metrics["attributes"][0]["groups"]
    assert group["A"]["confusion"] == {"tp": 6, "fp": 2, "tn": 8, "fn": 4}
    assert group["B"]["confusion"] == {"tp": 3, "fp": 1, "tn": 9, "fn": 7}
    assert group["A"]["rates"]["selection_rate"]["numerator"] == 8
    assert group["B"]["rates"]["selection_rate"]["denominator"] == 20
    assert metrics["model_accuracy"] == .65
    assert next(item for item in metrics["screening"] if item["metric"] == "selection_gap")["status"] == "within"
    parsed = np.array([line.split(",") for line in golden.decode().splitlines()[1:]])
    truth, prediction, sensitive = parsed[:, 0].astype(int), parsed[:, 1].astype(int), parsed[:, 2]
    for key, oracle in [
        ("selection_gap", demographic_parity_difference), ("selection_ratio", demographic_parity_ratio),
        ("equalized_odds", equalized_odds_difference),
    ]:
        assert values[key] == pytest.approx(oracle(truth, prediction, sensitive_features=sensitive))


def test_undefined_and_suppressed_evidence(client, decision_config):
    data = b"label,decision,region,gender\n1,0,A,X\n1,0,A,Y\n0,0,B,X\n"
    result = upload(client, data, {**decision_config, "reference_groups": {"region": "B"}}).json()["results"]
    attr = result["attributes"][0]
    assert attr["metrics"]["selection_ratio"]["reason"] == "No positive reference rate."
    assert attr["metrics"]["selection_gap"]["value"] == 0
    assert attr["metrics"]["equalized_odds"]["value"] is None
    assert attr["groups"]["B"]["rates"]["tpr"]["denominator"] == 0
    assert attr["groups"]["A"]["rates"]["fpr"]["denominator"] == 0
    assert attr["groups"]["A"]["rates"]["precision"]["value"] is None
    assert attr["groups"]["A"]["reference_ratio"]["value"] is None
    assert result["risk_level"] is None
    intersection = upload(client, data, {**decision_config, "sensitive_columns": ["region", "gender"],
                                         "intersection": ["region", "gender"], "minimum_support": 2}).json()["results"]
    assert len(intersection["attributes"]) == 3
    assert len(intersection["attributes"][2]["groups"]) == 3
    assert all(item["rates"]["selection_rate"]["status"] == "suppressed" for item in intersection["attributes"][2]["groups"].values())
    one = upload(client, data.replace(b",B,", b",A,"), decision_config).json()["results"]
    assert one["summary"]["selection_gap"]["value"] is None


def baseline_rows():
    rows = ["label,region,quantity,signal,applicant_id"]
    rows.extend(f"{i%2+1},{'East' if i%4<2 else 'West'},{i%5},{i%2},{i}" for i in range(40))
    return "\n".join(rows).encode()


def baseline_config():
    return {"mode": "baseline", "outcome_column": "label", "positive_label": "2", "event_name": "Selected",
            "sensitive_columns": ["region"], "feature_columns": ["quantity", "signal"]}


def test_numbers_and_original_groups_on_same_holdout(client):
    data = baseline_rows()
    first = upload(client, data, baseline_config()).json()["results"]
    assert first["population"]["training_rows"] == 28
    assert first["population"]["evaluation_rows"] == first["accuracy"]["denominator"] == 12
    groups = first["attributes"][0]["groups"]
    assert set(groups) == {"East", "West"}
    assert sum(group["count"] for group in groups.values()) == 12
    assert all(0 <= group["rates"]["selection_rate"]["value"] <= 1 for group in groups.values())
    assert "applicant_id" not in first["features"]
    assert "applicant_id" not in first["feature_evidence"]["encoded_feature_map"]
    config = {**baseline_config(), "feature_columns": ["signal", "applicant_id"]}
    assert upload(client, data, config).json()["detail"]["code"] == "identifier_review"
    ignored = {**baseline_config(), "feature_columns": None, "ignored_columns": ["applicant_id"]}
    second = upload(client, data, ignored).json()["results"]
    assert second["attributes"] == first["attributes"]


def test_encoder_does_not_learn_test_categories_or_slice_features():
    from app.models.audit_config import AuditConfig
    from app.services.bias_engine import prepare, run_audit, split_rows
    from app.services.csv_input import inspect_csv

    frame, _ = inspect_csv(baseline_rows())
    features = [f"noise_{i}" for i in range(10)] + ["signal", "category"]
    for name in features:
        if name != "signal":
            frame[name] = "blue"
    config = AuditConfig.model_validate({**baseline_config(), "feature_columns": features})
    _, evaluation = split_rows(prepare(frame, config), config)
    frame.loc[evaluation[0], "category"] = "evaluation_only"
    result, fitted = run_audit(frame, config)
    encoder = fitted.pipeline.named_steps["features"].named_transformers_["nominal"]["encode"]
    assert all("evaluation_only" not in categories for categories in encoder.categories_)
    assert result["feature_evidence"]["importance"][0]["feature"] == "signal"
    assert result["feature_evidence"]["shap_status"] == "skipped"
    assert all(item["value"] is None for item in result["proxy_evidence"] if item["feature"].startswith("noise_"))


def test_nominal_association_unchanged_by_recoding():
    from types import SimpleNamespace
    from app.models.audit_config import AuditConfig
    from app.services.bias_engine import prepare, proxies

    config = AuditConfig.model_validate({**baseline_config(), "feature_columns": ["color"]})
    frame = pd.DataFrame({"label": ["1", "2", "1", "2", "1", "2"], "region": ["X", "Y", "Z"] * 2,
                          "color": ["blue", "red", "green"] * 2})
    fitted = SimpleNamespace(features=["color"], numeric=[])
    def association(raw):
        return proxies(prepare(raw, config), fitted, frame.index, config)[0]["value"]
    renamed = frame.assign(region=frame.region.map({"X": "ZZ", "Y": "ZY", "Z": "ZA"}))
    assert association(frame) == association(renamed) == 1
