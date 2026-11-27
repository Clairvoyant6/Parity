export type Mode = 'outcomes' | 'decisions' | 'baseline';
export type EventDirection = 'favorable' | 'adverse' | 'neutral';
export type ScoreDirection = 'at_or_above' | 'at_or_below';
export type ScreeningKey = 'selection_ratio' | 'selection_gap' | 'equalized_odds' | 'precision_gap';
export type MetricKey = ScreeningKey | 'tpr_gap' | 'fpr_gap';
export type RateKey = 'selection_rate' | 'outcome_rate' | 'tpr' | 'fpr' | 'precision';

export interface ScreeningPolicy {
  selection_ratio_min: number;
  selection_gap_max: number;
  equalized_odds_max: number;
  precision_gap_max: number;
  source: string;
}

export interface AuditConfig {
  version: 1;
  mode: Mode;
  outcome_column: string | null;
  prediction_column: string | null;
  score_column: string | null;
  positive_label: string | null;
  decision_positive_label: string | null;
  event_name: string;
  event_direction: EventDirection;
  score_threshold: number | null;
  score_direction: ScoreDirection;
  sensitive_columns: string[];
  feature_columns: string[] | null;
  ignored_columns?: string[] | null;
  reviewed_features: string[];
  domain: string;
  unknown_groups: 'exclude' | 'include';
  minimum_support: number;
  bootstrap_samples: number;
  reference_groups: Record<string, string>;
  intersection: [string, string] | null;
  numeric_group_columns: string[];
  group_bands: Record<string, number[]>;
  split_strategy: 'stratified' | 'group' | 'time';
  split_column: string | null;
  cluster_column: string | null;
  screening: ScreeningPolicy;
  retain_source: boolean;
}

export interface Interval {
  lower: number | null;
  upper: number | null;
  replicates: number;
  undefined: number;
  stable: boolean;
}

export interface Rate {
  numerator: number;
  denominator: number;
  value: number | null;
  status: 'defined' | 'undefined' | 'suppressed';
  reason: string | null;
  interval: Interval | null;
}

export interface Comparison {
  value: number | null;
  status: 'defined' | 'undefined';
  reason: string | null;
  pair: [string, string] | null;
  eligible_groups: string[];
  unavailable_groups: string[];
  interval: Interval | null;
}

export interface Group {
  count: number;
  matched_truth: number;
  rates: Record<RateKey, Rate>;
  reference_ratio: Comparison;
  confusion: Record<'tp' | 'fp' | 'tn' | 'fn', number> | null;
  small_group: boolean;
}

export interface Attribute {
  id: string;
  label: string;
  columns: string[];
  evaluated_rows: number;
  groups: Record<string, Group>;
  reference_group: string | null;
  metrics: Record<MetricKey, Comparison>;
}

export interface Reference {
  id: string;
  title: string;
  url: string;
  section: string;
  date: string;
}

export interface Explanation {
  version: number;
  provider: string;
  model: string | null;
  text: string;
  references: Reference[];
  reference_index_version?: number | null;
  fallback_reason: string | null;
}

export interface ProxyEvidence {
  feature: string;
  attribute: string;
  n: number;
  value: number | null;
  threshold: number | null;
  flagged: boolean;
  reason: string | null;
  method: string;
  distributions?: Array<{ group: string; count: number; median: number }>;
}

export interface Result {
  metric_version: 2;
  attributes: Attribute[];
  summary: Record<ScreeningKey, Comparison & { attribute: string | null }>;
  screening: Array<{ metric: ScreeningKey; value: number | null; threshold: number; direction: string;
    status: 'within' | 'outside' | 'unavailable'; source: string; scope: string | null; limitation: string }>;
  population: { input_rows: number; retained_rows: number; training_rows: number; evaluation_rows: number;
    observed_outcome_rows: number; matched_truth_rows: number; missing_truth_pairs: number;
    exclusions: Record<string, number> };
  method: { prediction_source: string; evaluation: string; seed: number | null; engine: string;
    holdout_fraction: number | null; python: string; pandas: string; scikit_learn: string | null;
    intervals: { confidence: number; replicates: number; seed: number; method: string; limitations: string } };
  features: string[];
  feature_evidence: { method: string; importance: Array<{ feature: string; value: number }>;
    encoded_feature_map: Record<string, { start: number; end_exclusive: number }>;
    shap_status: 'skipped' | 'failed' | 'computed'; shap_evaluated_rows: number | null } | null;
  proxy_evidence: ProxyEvidence[];
  accuracy: Rate;
  model_accuracy: number | null;
  bias_risk_score: number | null;
  risk_level: 'HIGH' | 'MEDIUM' | 'LOW' | null;
  risk_heuristic: { version: number; inputs: Partial<Record<ScreeningKey, number>>; method: string; reason: string | null };
  warnings: string[];
  explanation: Explanation | null;
}

export interface AuditCommon {
  analysis_id: string;
  created_at: string | null;
  filename: string;
  target_column: string;
  sensitive_columns: string[];
  domain: string;
  persistence: { saved: boolean; warning: string | null; recovery_token?: string; recovery_job_id?: string };
  status: 'success';
}

export interface Audit extends AuditCommon {
  snapshot_version: 2;
  configuration: AuditConfig;
  input_fingerprint: string;
  results: Result;
  provenance: Provenance;
}

export interface HistoricalAudit extends AuditCommon {
  snapshot_version: 1;
  configuration: null;
  results: Record<string, unknown>;
  legacy_note: string;
  explanation?: string | null;
}

export type Snapshot = Audit | HistoricalAudit;

export interface Profile {
  type: 'categorical' | 'numeric';
  distinct: number;
  missing: number;
  values: Array<{ value: string; count: number }>;
  alerts: string[];
}

export interface Preview {
  columns: string[];
  shape: { rows: number | null; cols: number };
  preview: Array<Record<string, string | null>>;
  profiles: Record<string, Profile>;
  profiled_rows: number;
}

export interface Provenance {
  kind?: string;
  version?: string;
  source: string | null;
  methodology?: string | null;
  redistribution?: string;
  row_grain?: string;
  cohort?: string | null;
  outcome_meaning?: string;
  transformation?: string;
  checksum_sha256?: string;
  row_count?: number;
  column_count?: number;
  duplicate_value_rows?: number;
}

export interface Dataset {
  dataset_id: string; name: string; filename: string; domain: string; description: string;
  download_url: string; available_columns: string[];
  suggested_target_column: string; suggested_sensitive_columns: string[];
  suggested_event_name: string; suggested_event_direction: EventDirection; suggested_positive_label: string;
  suggested_mode: Mode; suggested_score_column: string | null; suggested_score_threshold: number | null;
  suggested_group_bands: Record<string, number[]>; metadata: Provenance;
}

export interface Limits {
  upload_bytes: number;
  max_rows: number;
  max_columns: number;
  source_hours: number;
  provider_available: boolean;
}

export interface Job {
  job_id: string;
  analysis_id: string | null;
  state: 'queued' | 'running' | 'cancel-requested' | 'cancelled' | 'succeeded' | 'completed-unsaved' | 'failed';
  audit: Audit | null;
  stage: string;
  error: ApiErrorDetail | null;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  field?: string | null;
  correction?: string | null;
  request_id?: string;
  columns?: string[];
}

export interface HistoryItem {
  analysis_id: string;
  filename: string;
  created_at: string | null;
  event_name: string | null;
  mode: Mode | null;
}

export interface ScenarioOptions {
  columns: Array<Profile & { column: string; kind: string; unit: string }>;
  score_threshold: number | null;
  score_direction: ScoreDirection;
  expires_at: string;
}

export interface ScenarioInput {
  kind: 'replace' | 'threshold';
  column?: string;
  original_value?: string | null;
  new_value?: string;
  threshold?: number;
}

export interface ScenarioResult {
  scenario_id: string;
  kind: string;
  impact: string;
  parameters: ScenarioInput;
  created_at: string;
  rows_matched: number;
  rows_changed: number;
  evaluation_rows: number;
  evaluation_rows_changed: number;
  predictions_changed: number;
  original_risk_score: number | null;
  modified_risk_score: number | null;
  tolerance: number;
  deltas: Array<{ metric: ScreeningKey; before: number | null; after: number | null; delta: number | null; status: string }>;
}
