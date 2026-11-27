"""Versioned audit response types for the API and its OpenAPI schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.audit_config import AuditConfig

ScreenKey = Literal["selection_ratio", "selection_gap", "equalized_odds", "precision_gap"]
MetricKey = Literal["selection_ratio", "selection_gap", "equalized_odds", "precision_gap", "tpr_gap", "fpr_gap"]
RateKey = Literal["selection_rate", "outcome_rate", "tpr", "fpr", "precision"]


class Contract(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, protected_namespaces=('model_validate', 'model_dump'))


class Interval(Contract):
    lower: float | None
    upper: float | None
    replicates: int
    undefined: int
    stable: bool


class Rate(Contract):
    numerator: int
    denominator: int
    value: float | None
    status: Literal["defined", "undefined", "suppressed"]
    reason: str | None
    interval: Interval | None


class Comparison(Contract):
    value: float | None
    status: Literal["defined", "undefined"]
    reason: str | None
    pair: tuple[str, str] | None
    eligible_groups: list[str]
    unavailable_groups: list[str]
    interval: Interval | None


class SummaryComparison(Comparison):
    attribute: str | None


class Group(Contract):
    count: int
    matched_truth: int
    rates: dict[RateKey, Rate]
    reference_ratio: Comparison
    confusion: dict[Literal["tp", "fp", "tn", "fn"], int] | None
    small_group: bool


class Attribute(Contract):
    id: str
    label: str
    columns: list[str]
    evaluated_rows: int
    groups: dict[str, Group]
    reference_group: str | None
    metrics: dict[MetricKey, Comparison]


class Screening(Contract):
    metric: ScreenKey
    value: float | None
    threshold: float
    direction: str
    status: Literal["within", "outside", "unavailable"]
    source: str
    scope: str | None
    limitation: str


class Population(Contract):
    input_rows: int
    retained_rows: int
    training_rows: int
    evaluation_rows: int
    observed_outcome_rows: int
    matched_truth_rows: int
    missing_truth_pairs: int
    exclusions: dict[str, int]


class IntervalMethod(Contract):
    confidence: float
    replicates: int
    seed: int
    method: str
    limitations: str


class Method(Contract):
    prediction_source: str
    evaluation: str
    holdout_fraction: float | None
    seed: int | None
    engine: str
    python: str
    pandas: str
    scikit_learn: str | None
    intervals: IntervalMethod


class Importance(Contract):
    feature: str
    value: float


class EncodedSpan(Contract):
    start: int
    end_exclusive: int


class FeatureEvidence(Contract):
    method: str
    importance: list[Importance]
    encoded_feature_map: dict[str, EncodedSpan]
    shap_status: Literal["skipped", "failed", "computed"]
    shap_evaluated_rows: int | None


class Distribution(Contract):
    group: str
    count: int
    median: float


class ProxyEvidence(Contract):
    feature: str
    attribute: str
    n: int
    value: float | None
    threshold: float | None
    flagged: bool
    reason: str | None
    method: str
    distributions: list[Distribution] | None = None


class Reference(Contract):
    id: str
    title: str
    url: str
    section: str
    date: str


class Explanation(Contract):
    version: int
    provider: str
    model: str | None
    text: str
    references: list[Reference]
    reference_index_version: int | None = None
    fallback_reason: str | None


class Heuristic(Contract):
    version: int
    inputs: dict[ScreenKey, float]
    method: str
    reason: str | None


class Result(Contract):
    metric_version: Literal[2]
    attributes: list[Attribute]
    summary: dict[ScreenKey, SummaryComparison]
    screening: list[Screening]
    population: Population
    method: Method
    features: list[str]
    feature_evidence: FeatureEvidence | None
    proxy_evidence: list[ProxyEvidence]
    accuracy: Rate
    model_accuracy: float | None
    bias_risk_score: float | None
    risk_level: Literal["HIGH", "MEDIUM", "LOW"] | None
    risk_heuristic: Heuristic
    warnings: list[str]
    explanation: Explanation | None


class Provenance(Contract):
    kind: str
    source: str | None
    format: str | None = None
    version: str | None = None
    methodology: str | None = None
    redistribution: str | None = None
    row_grain: str | None = None
    cohort: str | None = None
    outcome_meaning: str | None = None
    transformation: str | None = None
    checksum_sha256: str | None = None
    row_count: int | None = None
    column_count: int | None = None
    duplicate_value_rows: int | None = None
    columns: list[str] | None = None


class Persistence(Contract):
    saved: bool
    warning: str | None
    recovery_token: str | None = None
    recovery_job_id: str | None = None


class AuditCommon(Contract):
    status: Literal["success"]
    analysis_id: str
    filename: str
    created_at: str | None
    target_column: str
    sensitive_columns: list[str]
    domain: str
    persistence: Persistence


class AuditSnapshot(AuditCommon):
    snapshot_version: Literal[2]
    configuration: AuditConfig
    input_fingerprint: str
    provenance: Provenance
    results: Result


class HistoricalSnapshot(AuditCommon):
    snapshot_version: Literal[1]
    configuration: None
    input_fingerprint: None
    provenance: None
    results: dict
    legacy_note: str
    explanation: str | None
    bias_risk_score: float | None
    mode: None
    event_name: None
