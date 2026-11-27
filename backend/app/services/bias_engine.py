"""Prepare audit populations and generate held-out or supplied binary decisions."""

import math
import platform
from dataclasses import dataclass

import numpy as np
import pandas as pd
import sklearn
from scipy.stats import chi2_contingency
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.model_selection import GroupShuffleSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from app.core.config import settings
from app.core.errors import AuditError
from app.models.audit_config import AuditConfig
from app.services.csv_input import (
    MAX_ENCODED_CELLS, MAX_FEATURE_LEVELS, column_profile, finite_number, numeric_column,
)
from app.services.fairness_metrics import SEED, aggregate, intersection_key

ENGINE_VERSION = "2.0"
HOLDOUT = 0.30
MAX_GROUPS = 250
FLOAT32_LIMIT = float(np.finfo(np.float32).max)


@dataclass
class Prepared:
    frame: pd.DataFrame
    truth: pd.Series | None
    decisions: pd.Series | None
    scores: pd.Series | None
    groups: pd.DataFrame
    cluster: pd.Series | None
    features: list[str]
    retained: pd.Index
    exclusions: dict


@dataclass
class Fitted:
    pipeline: Pipeline
    numeric: list[str]
    features: list[str]
    evaluation_rows: list[int]
    training_rows: int


def legacy_config(target: str, sensitive: list[str], domain: str) -> AuditConfig:
    return AuditConfig(mode="baseline", outcome_column=target, sensitive_columns=sensitive,
                       domain=domain, event_name="Positive outcome")


def config_error(code, message, field, correction=None):
    return AuditError(code, message, field, correction)


def validate_roles(frame, config, *, legacy=False):
    outcome, decision, score = config.outcome_column, config.prediction_column, config.score_column
    if config.mode in {"outcomes", "baseline"} and (not outcome or decision or score):
        raise config_error("outcome_role", "This mode requires one outcome column.", "outcome_column",
                           "Set a target and clear the supplied predictions and scores.")
    if config.mode == "decisions" and bool(decision) == bool(score):
        raise config_error("decision_role", "Choose one decision or score column.", "prediction_column")
    if score and config.score_threshold is None or not score and config.score_threshold is not None:
        raise config_error("score_cutoff", "Set a finite cutoff only when using a score column.", "score_threshold")
    if config.mode != "baseline" and (config.feature_columns is not None or config.ignored_columns is not None
                                      or config.split_column or config.split_strategy != "stratified"):
        raise config_error("baseline_roles", "Features and split choices apply to a baseline fit.", "feature_columns")
    if config.mode == "baseline" and config.split_strategy != "stratified" and not config.split_column:
        raise config_error("split_column", "Choose a person or time column for this split.", "split_column")
    if config.split_strategy == "stratified" and config.split_column:
        raise config_error("split_column", "Group and time splits use a split column.", "split_column")
    if config.feature_columns is not None and config.ignored_columns is not None:
        raise config_error("feature_policy", "Submit an allowlist or an ignore list.", "feature_columns")
    protected = list(config.sensitive_columns)
    roles = [column for column in [outcome, decision, score, *protected] if column]
    roles += config.ignored_columns or []
    roles += config.feature_columns or []
    if len(roles) != len(set(roles)):
        raise config_error("overlapping_roles", "A column can have only one audit role.", "sensitive_columns",
                           "Assign each outcome, decision, sensitive attribute and feature a distinct role.")
    all_names = roles + [name for name in [config.cluster_column, config.split_column] if name]
    missing = sorted(set(all_names).difference(frame.columns))
    if missing:
        raise AuditError("missing_columns", "These columns were not found in the CSV.", "columns",
                         "Use the canonical names returned by preview.",
                         extra={"missing_columns": missing, "available_columns": frame.columns.tolist()})
    for name in (config.split_column, config.cluster_column):
        if name and name in (outcome, decision, score):
            raise config_error("overlapping_roles", "A split or cluster column cannot contain the audited event.", "split_column")
    if config.intersection and (len(set(config.intersection)) != 2 or not set(config.intersection) <= set(protected)):
        raise config_error("intersection_columns", "Choose two distinct sensitive columns for the intersection.", "intersection")
    valid_references = set(protected)
    if config.intersection:
        intersection = intersection_key(config.intersection)
        while intersection in protected:
            intersection = ":" + intersection
        valid_references.add(intersection)
    if not set(config.reference_groups) <= valid_references:
        raise config_error("reference_attribute", "A reference group must belong to a selected attribute.", "reference_groups")
    if not set(config.numeric_group_columns) <= set(protected):
        raise config_error("numeric_groups", "Only selected sensitive columns can be marked numeric.", "numeric_group_columns")
    for name, boundaries in config.group_bands.items():
        if name not in protected or not 1 <= len(boundaries) <= 20 or sorted(set(boundaries)) != boundaries:
            raise config_error("group_bands", "Use increasing, unique band boundaries for a sensitive column.", "group_bands")
    if config.mode != "baseline":
        return []
    excluded = {outcome, *protected, config.split_column, config.cluster_column, *(config.ignored_columns or [])}
    candidates = [name for name in frame.columns if name not in excluded]
    if not legacy and config.feature_columns is None and config.ignored_columns is None:
        raise config_error("feature_policy", "Approve features or submit the ignored columns.", "feature_columns")
    features = config.feature_columns if config.feature_columns is not None else candidates
    if not set(features) <= set(candidates):
        raise config_error("overlapping_roles", "Split and cluster columns cannot be model inputs.", "feature_columns")
    reviewed = set(config.reviewed_features)
    alerts = {name: column_profile(frame[name], max_values=0)["alerts"] for name in features}
    identifiers = [name for name in features if "likely_identifier_or_free_text" in alerts[name] and name not in reviewed]
    if legacy:
        features = [name for name in features if name not in identifiers]
    elif identifiers:
        raise AuditError("identifier_review", "Review likely identifiers or unique free text before fitting.", "reviewed_features",
                         "Ignore these columns or explicitly approve them.", extra={"columns": identifiers})
    if not features:
        raise config_error("no_features", "Choose at least one usable feature.", "feature_columns",
                           "Or run a dataset outcomes audit.")
    return features


def binary(series, label, field, *, legacy=False):
    values = set(series.dropna().unique())
    if len(values) > 2:
        raise config_error("unsupported_labels", "Use a binary label with at most two distinct values.", field,
                           "Map classes into two values before uploading, or choose a numeric score and cutoff.")
    if label is None and legacy and values <= {"0", "1"}:
        label = "1"
    if label is None or not label.strip():
        raise config_error("positive_label_required", "Choose the value that represents the positive event.", field)
    if len(values) == 2 and label not in values:
        raise config_error("unknown_positive_label", "The chosen positive value is absent from this column.", field)
    return series.map(lambda value: None if value is None else int(value == label)).astype("Float64")


def prepare(frame, config, *, legacy=False):
    features = validate_roles(frame, config, legacy=legacy)
    truth = (binary(frame[config.outcome_column], config.positive_label, "positive_label", legacy=legacy)
             if config.outcome_column else None)
    scores = decisions = None
    if config.mode == "outcomes":
        decisions = truth
    if config.prediction_column:
        decisions = binary(frame[config.prediction_column], config.decision_positive_label or config.positive_label,
                           "decision_positive_label", legacy=legacy)
    if config.score_column:
        raw = frame[config.score_column]
        scores = raw.map(finite_number).astype(float)
        if (raw.notna() & scores.isna()).any():
            raise config_error("invalid_scores", "Scores must be finite numbers.", "score_column",
                               "Remove nonnumeric, infinite or NaN score values.")
        decisions = threshold_decisions(scores, config.score_threshold, config.score_direction)

    exclusions = {}
    valid = pd.Series(True, index=frame.index)

    def exclude(reason, missing):
        exclusions[reason] = int((valid & missing).sum())
        valid.loc[missing] = False

    if config.mode in {"outcomes", "baseline"}:
        exclude("missing_outcome", truth.isna())
    if config.mode == "decisions":
        exclude("missing_score" if scores is not None else "missing_decision", decisions.isna())
    groups = frame[config.sensitive_columns].copy()
    for column, boundaries in config.group_bands.items():
        raw = groups[column]
        numeric = raw.map(finite_number)
        if (raw.notna() & numeric.isna()).any():
            raise config_error("invalid_band_data", "Bands require finite numeric group values.", "group_bands")
        formatted = [format(bound, ".15g") for bound in boundaries]
        labels = [f"< {formatted[0]}", *(f"{a} to < {b}" for a, b in zip(formatted, formatted[1:])),
                  f"≥ {formatted[-1]}"]
        indices = np.searchsorted(boundaries, numeric.to_numpy(dtype=float), side="right")
        groups[column] = pd.Series(np.asarray(labels, dtype=object)[indices], index=groups.index).where(numeric.notna())
    missing_groups = groups.isna().any(axis=1)
    if config.unknown_groups == "exclude":
        exclude("missing_group", missing_groups)
    else:
        for column in groups:
            name = "Unknown (missing)"
            observed = set(groups[column].dropna())
            while name in observed:
                name += "*"
            groups[column] = groups[column].fillna(name)
    for column, reason in [(config.split_column, "missing_split"), (config.cluster_column, "missing_cluster")]:
        if column:
            exclude(reason, frame[column].isna())
    retained = frame.index[valid]
    if not len(retained):
        raise config_error("no_complete_rows", "No rows are eligible with these column roles and missing-value settings.", "columns")
    for column in groups:
        if groups.loc[retained, column].nunique() > MAX_GROUPS:
            raise config_error("group_cardinality", f"A sensitive column exceeds {MAX_GROUPS} groups.", "sensitive_columns",
                               "Use numeric bands or choose a lower-cardinality attribute.")
    if config.intersection and len(groups.loc[retained, list(config.intersection)].drop_duplicates()) > MAX_GROUPS:
        raise config_error("intersection_cardinality", f"The intersection exceeds {MAX_GROUPS} groups.", "intersection")
    cluster = config.cluster_column or (config.split_column if config.split_strategy == "group" else None)
    return Prepared(frame, truth, decisions, scores, groups, frame[cluster] if cluster else None,
                    features, retained, exclusions)


def threshold_decisions(scores, cutoff, direction):
    selected = scores.ge(cutoff) if direction == "at_or_above" else scores.le(cutoff)
    return selected.astype("Float64").where(scores.notna())


def split_rows(prepared, config):
    retained = prepared.retained
    y = prepared.truth.loc[retained].astype(int)
    if y.nunique() != 2 or y.value_counts().min() < 2:
        raise config_error("split_class_support", "A baseline requires at least two rows for each class.", "outcome_column",
                           "Choose dataset outcomes or add more examples from the minority class.")
    try:
        if config.split_strategy == "group":
            splitter = GroupShuffleSplit(n_splits=1, test_size=HOLDOUT, random_state=SEED)
            train_ids, evaluation_ids = next(splitter.split(retained, y, prepared.frame.loc[retained, config.split_column]))
            train, evaluation = retained[train_ids], retained[evaluation_ids]
        elif config.split_strategy == "time":
            times = pd.to_datetime(prepared.frame.loc[retained, config.split_column], format="mixed", errors="coerce", utc=True)
            if times.isna().any():
                raise config_error("invalid_split_time", "Some split times could not be parsed.", "split_column",
                                   "Use ISO 8601 dates or timestamps.")
            ordered = times.sort_values(kind="stable")
            boundary = ordered.iloc[len(ordered) - math.ceil(len(ordered) * HOLDOUT)]
            train, evaluation = ordered.index[ordered < boundary], ordered.index[ordered >= boundary]
        else:
            train, evaluation = train_test_split(retained, test_size=HOLDOUT, random_state=SEED, stratify=y)
    except ValueError as exc:
        raise config_error("split_class_support", "The requested holdout cannot support both classes.", "split_strategy",
                           "Try dataset outcomes or provide more complete data.") from exc
    if y.loc[train].nunique() < 2 or y.loc[evaluation].nunique() < 2:
        raise config_error("split_class_support", "The selected split did not retain both classes in both subsets.",
                           "split_strategy", "Choose a supported split or use dataset outcomes.")
    return train, evaluation


def model_frame(frame, features, numeric):
    values = frame[features].copy()
    for name in values:
        if name in numeric:
            numeric_values = values[name].map(finite_number).astype(float)
            if numeric_values.abs().gt(FLOAT32_LIMIT).any():
                raise config_error("model_numeric_range", "A numeric feature is outside the baseline's supported range.",
                                   "feature_columns", "Scale large numeric values before fitting or prediction.")
            values[name] = numeric_values
        else:
            values[name] = values[name].where(values[name].notna(), np.nan).astype(object)
    return values


def train_model(prepared, config):
    train, evaluation = split_rows(prepared, config)
    raw_train = prepared.frame.loc[train, prepared.features]
    numeric = [name for name in prepared.features if numeric_column(raw_train[name])]
    nominal = [name for name in prepared.features if name not in numeric]
    category_counts = raw_train[nominal].nunique(dropna=False)
    if (category_counts > MAX_FEATURE_LEVELS).any() or (
        len(prepared.retained) * (len(numeric) + int(category_counts.sum())) > MAX_ENCODED_CELLS
    ):
        raise config_error("encoded_expansion", "The approved features would create too many encoded values.", "feature_columns",
                           "Ignore high-cardinality columns or use fewer features.")
    transform = ColumnTransformer([
        ("numeric", SimpleImputer(strategy="median", keep_empty_features=True), numeric),
        ("nominal", Pipeline([
            ("impute", SimpleImputer(strategy="constant", fill_value="\x00", keep_empty_features=True)),
            ("encode", OneHotEncoder(handle_unknown="ignore")),
        ]), nominal),
    ])
    model = Pipeline([("features", transform), ("forest", RandomForestClassifier(
        n_estimators=50, max_depth=10, random_state=SEED, n_jobs=1,
    ))])
    model.fit(model_frame(raw_train, prepared.features, numeric), prepared.truth.loc[train].astype(int))
    return Fitted(model, numeric, prepared.features, evaluation.tolist(), len(train))


def predict(fitted, frame, evaluation):
    return pd.Series(fitted.pipeline.predict(model_frame(frame.loc[evaluation], fitted.features, fitted.numeric)),
                     index=evaluation)


def feature_evidence(fitted, frame, evaluation):
    transform = fitted.pipeline.named_steps["features"]
    forest = fitted.pipeline.named_steps["forest"]
    nominal = [name for name in fitted.features if name not in fitted.numeric]
    widths = [1] * len(fitted.numeric)
    if nominal:
        widths.extend(len(categories) for categories in transform.named_transformers_["nominal"]["encode"].categories_)
    feature_map = {}
    start = 0
    for name, width in zip([*fitted.numeric, *nominal], widths):
        feature_map[name] = {"start": start, "end_exclusive": start + width}
        start += width
    weights = forest.feature_importances_
    method = "Random forest impurity importance (encoded columns summed per source feature)"
    shap_state = "skipped"
    observed = None
    if settings.PARITY_ENABLE_SHAP:
        try:
            import shap
            rows = evaluation[:100]
            data = transform.transform(model_frame(frame.loc[rows], fitted.features, fitted.numeric))
            data = data.toarray() if hasattr(data, "toarray") else data
            raw = shap.TreeExplainer(forest).shap_values(data)
            values = raw[1] if isinstance(raw, list) else np.asarray(raw)[..., 1] if np.ndim(raw) == 3 else raw
            if np.shape(values) != data.shape or not np.isfinite(values).all():
                raise ValueError("Unexpected SHAP output")
            weights = np.abs(values).mean(axis=0)
            shap_state = "computed"
            observed = len(rows)
            method = "Mean absolute TreeSHAP for the positive class (encoded weights summed per source feature)"
        except Exception:
            shap_state = "failed"
    importance = [{"feature": name, "value": float(weights[span["start"]:span["end_exclusive"]].sum())}
                  for name, span in feature_map.items()]
    return {"method": method, "importance": sorted(importance, key=lambda row: (-row["value"], row["feature"])),
            "encoded_feature_map": feature_map, "shap_status": shap_state, "shap_evaluated_rows": observed}


def proxies(prepared, fitted, evaluation, config):
    records = []
    for column in config.sensitive_columns:
        raw_group = prepared.groups.loc[evaluation, column]
        group_numeric = column in config.numeric_group_columns and column not in config.group_bands and numeric_column(raw_group)
        for feature in fitted.features:
            pairs = pd.DataFrame({"feature": prepared.frame.loc[evaluation, feature], "group": raw_group}).dropna()
            pair = {"feature": feature, "attribute": column, "n": len(pairs), "value": None,
                    "threshold": 0.5, "flagged": False, "reason": "Requires variation in both variables."}
            x_numeric = feature in fitted.numeric
            if x_numeric and group_numeric:
                pair["method"] = "Pearson correlation"
                numeric = pairs.apply(lambda col: col.map(finite_number)).dropna()
                pair["n"] = len(numeric)
                if len(numeric) > 1 and numeric.nunique().min() > 1:
                    pair["value"] = finite_number(numeric.corr().iloc[0, 1])
            elif not x_numeric and not group_numeric:
                pair["method"] = "Cramér’s V"
                table = pd.crosstab(pairs["feature"], pairs["group"])
                if not table.empty and min(table.shape) > 1:
                    chi2 = chi2_contingency(table, correction=False)[0]
                    pair["value"] = min(1.0, float(np.sqrt(chi2 / (len(pairs) * (min(table.shape) - 1)))))
            else:
                pair["method"] = "Numeric distributions by category"
                number_name, category_name = ("feature", "group") if x_numeric else ("group", "feature")
                pairs[number_name] = pairs[number_name].map(finite_number)
                distribution = pairs.dropna().groupby(category_name)[number_name].agg(["size", "median"])
                pair["n"] = int(distribution["size"].sum())
                pair["distributions"] = [{"group": str(name), "count": int(row["size"]), "median": float(row["median"])}
                                         for name, row in distribution.iterrows()]
                pair["reason"] = "Distributions shown without a scalar association."
                pair["threshold"] = None
            if pair["value"] is not None:
                pair["flagged"] = abs(pair["value"]) >= pair["threshold"]
                pair["reason"] = None
            records.append(pair)
    return records


def run_audit(frame, config, *, fitted=None, legacy=False, progress=lambda stage: None):
    progress("validating")
    prepared = prepare(frame, config, legacy=legacy)
    if config.mode == "baseline":
        progress("fitting")
        fitted = fitted or train_model(prepared, config)
    progress("evaluating")
    evaluation = pd.Index(fitted.evaluation_rows) if fitted else prepared.retained
    decisions = predict(fitted, frame, evaluation) if fitted else prepared.decisions
    evaluation_truth = prepared.truth.loc[evaluation] if prepared.truth is not None else None
    truth_count = int(evaluation_truth.notna().sum()) if evaluation_truth is not None else 0
    results = aggregate(prepared.truth, decisions, prepared.groups, evaluation, config, cluster=prepared.cluster)
    for attribute in results["attributes"]:
        reference = config.reference_groups.get(attribute["id"])
        if reference is not None and reference not in attribute["groups"]:
            raise config_error("reference_group", "The chosen reference is absent from the evaluation population.",
                               "reference_groups", "Choose an evaluated group or use the automatic reference.")
    results.update({
        "metric_version": 2,
        "population": {"input_rows": len(frame), "retained_rows": len(prepared.retained),
                       "training_rows": fitted.training_rows if fitted else 0, "evaluation_rows": len(evaluation),
                       "observed_outcome_rows": truth_count,
                       "matched_truth_rows": truth_count if config.mode != "outcomes" else 0,
                       "missing_truth_pairs": len(evaluation) - truth_count if config.mode == "decisions" else 0,
                       "exclusions": prepared.exclusions},
        "method": {"prediction_source": "Parity random forest" if fitted else "Supplied score and cutoff" if config.score_column
                   else "Supplied decisions" if config.prediction_column else "Observed dataset outcomes",
                   "evaluation": config.split_strategy if fitted else "eligible source rows",
                   "holdout_fraction": HOLDOUT if fitted else None, "seed": SEED if fitted else None,
                   "engine": ENGINE_VERSION, "python": platform.python_version(), "pandas": pd.__version__,
                   "scikit_learn": sklearn.__version__ if fitted else None,
                   "intervals": {"confidence": 0.95, "replicates": config.bootstrap_samples, "seed": SEED,
                                 "method": "Cluster percentile bootstrap" if prepared.cluster is not None
                                 else "Paired percentile bootstrap stratified within each reported group",
                                 "limitations": "Describes evaluation sampling only. Fitted models are held fixed. At least 80% defined draws are required."}},
        "features": prepared.features,
        "feature_evidence": feature_evidence(fitted, frame, evaluation) if fitted else None,
        "proxy_evidence": proxies(prepared, fitted, evaluation, config) if fitted else [],
        "warnings": [
            "Each comparison measures this dataset and event. Associations do not establish causation.",
            *([] if evaluation_truth is None or not truth_count or evaluation_truth.eq(1).any()
              else ["The configured positive outcome has no observed examples in the evaluation population."]),
            *([] if config.mode != "baseline" or config.split_strategy != "stratified"
              else ["Row-level split assumes independent rows. Use a group or time split for repeated people or temporal data."]),
            *([] if not any(group["small_group"] for attr in results["attributes"] for group in attr["groups"].values())
              else ["Some groups contain fewer than ten rows or fall below your minimum support. Review their counts and intervals."]),
        ],
    })
    return results, fitted


def compute_bias_metrics(df, target_column, sensitive_columns):
    """Compatibility entry point for the original baseline helper."""
    frame = df.apply(lambda col: col.map(lambda value: str(value) if pd.notna(value) else None))
    metrics, _ = run_audit(frame, legacy_config(target_column, sensitive_columns, "general"), legacy=True)
    return metrics
