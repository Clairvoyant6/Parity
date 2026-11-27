from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Column = Annotated[str, Field(min_length=1, max_length=256)]


class ScreeningPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selection_ratio_min: Fraction = 0.8
    selection_gap_max: Fraction = 0.2
    equalized_odds_max: Fraction = 0.2
    precision_gap_max: Fraction = 0.2
    source: str = Field(default="Parity example screening settings", min_length=1, max_length=200)


class AuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    mode: Literal["outcomes", "decisions", "baseline"]
    outcome_column: Column | None = None
    prediction_column: Column | None = None
    score_column: Column | None = None
    positive_label: str | None = Field(default=None, max_length=512)
    decision_positive_label: str | None = Field(default=None, max_length=512)
    event_name: str = Field(min_length=1, max_length=200)
    event_direction: Literal["favorable", "adverse", "neutral"] = "neutral"
    score_threshold: Finite | None = None
    score_direction: Literal["at_or_above", "at_or_below"] = "at_or_above"
    sensitive_columns: list[Column] = Field(min_length=1, max_length=8)
    feature_columns: list[Column] | None = Field(default=None, max_length=100)
    ignored_columns: list[Column] | None = Field(default=None, max_length=100)
    reviewed_features: list[Column] = Field(default_factory=list, max_length=100)
    domain: str = Field(default="general", max_length=80)
    unknown_groups: Literal["exclude", "include"] = "exclude"
    minimum_support: int = Field(default=1, ge=1, le=10000)
    bootstrap_samples: int = Field(default=200, ge=0, le=500)
    reference_groups: dict[str, str] = Field(default_factory=dict, max_length=9)
    intersection: tuple[Column, Column] | None = None
    numeric_group_columns: list[Column] = Field(default_factory=list, max_length=8)
    group_bands: dict[Column, list[Finite]] = Field(default_factory=dict, max_length=8)
    split_strategy: Literal["stratified", "group", "time"] = "stratified"
    split_column: Column | None = None
    cluster_column: Column | None = None
    screening: ScreeningPolicy = Field(default_factory=ScreeningPolicy)
    retain_source: bool = False

    @field_validator("positive_label", "decision_positive_label", mode="before")
    @classmethod
    def stringify_labels(cls, value):
        if isinstance(value, (bool, int, float)):
            return str(value)
        return value

    @field_validator("event_name")
    @classmethod
    def clean_event(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter the meaning of the positive event.")
        return value


class ScenarioConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["replace", "threshold"]
    column: Column | None = None
    original_value: str | None = Field(default=None, max_length=512)
    new_value: str | None = Field(default=None, max_length=512)
    threshold: Finite | None = None
