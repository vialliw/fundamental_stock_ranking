from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class WinsorizePercentiles(BaseModel):
    lower: float = 0.05
    upper: float = 0.95

    @field_validator("lower", "upper")
    @classmethod
    def _frac(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("winsorize percentile must be in [0,1]")
        return v


class SECRateLimitConfig(BaseModel):
    requests_per_second: float = 5.0
    max_retries: int = 5
    backoff_seconds: float = 1.0


class SECConfig(BaseModel):
    base_url: str = "https://data.sec.gov"
    archives_url: str = "https://www.sec.gov/Archives"
    user_agent: str = Field(..., min_length=1)
    timeout_seconds: float = 30.0
    rate_limit: SECRateLimitConfig


class CloudStorageConfig(BaseModel):
    enabled: bool = False
    provider: Literal["r2", "s3"] = "r2"
    bucket: str = ""
    remote_path: str = "fundamental_stock_ranking"
    endpoint: str = ""
    sync_database: bool = True
    sync_output: bool = True


class StorageConfig(BaseModel):
    database: Path
    raw_directory: Path
    parquet_directory: Path
    output_directory: Path
    companyfacts_mode: Literal["temporary", "keep", "r2"] = "temporary"
    submissions_mode: Literal["temporary", "keep", "r2"] = "keep"
    cloud: CloudStorageConfig = Field(default_factory=CloudStorageConfig)


class AnalysisConfig(BaseModel):
    currency: str = "USD"
    annual_periods: int = 5
    quarterly_periods: int = 12
    min_historical_years: int = 5


class RankingBaseConfig(BaseModel):
    winsorize_percentiles: WinsorizePercentiles
    missing_factor_policy: Literal["neutral", "exclude_factor", "penalize", "strict"] = "neutral"
    normalization: str = "cross_sectional_percentile"
    min_meaningful_group_size: int = 5
    methodology_version: str = "P0.x"


class LLMPackConfig(BaseModel):
    max_companies: int = 25
    include_all: bool = True


class AppConfig(BaseModel):
    sec: SECConfig
    storage: StorageConfig
    analysis: AnalysisConfig
    ranking: RankingBaseConfig
    llm_pack: LLMPackConfig = Field(default_factory=LLMPackConfig)


class UniverseConfig(BaseModel):
    name: str
    tickers: list[str] = Field(..., min_length=1)
    exclude: list[str] = Field(default_factory=list)
    asset_type: list[str] = Field(default_factory=lambda: ["equity"])

    @field_validator("tickers")
    @classmethod
    def _upper(cls, v: list[str]) -> list[str]:
        return [t.strip().upper() for t in v]

    @field_validator("exclude")
    @classmethod
    def _exclude_upper(cls, v: list[str]) -> list[str]:
        return [t.strip().upper() for t in v if t and t.strip()]

    @property
    def effective_tickers(self) -> list[str]:
        excluded = {x.strip().upper() for x in self.exclude if x and x.strip()}
        return [t for t in self.tickers if t not in excluded]


class FactorConfig(BaseModel):
    name: str = Field(..., min_length=1)


class GroupConfig(BaseModel):
    weight: float = Field(..., ge=0.0, le=1.0)
    factors: list[FactorConfig] = Field(..., min_length=1)

    @field_validator("weight")
    @classmethod
    def _weight(cls, v: float) -> float:
        return round(v, 4)


class QualityThresholds(BaseModel):
    insufficient_data_dq: float = 30
    exceptional_composite: float = 80
    exceptional_dq: float = 80
    excellent_composite: float = 70
    excellent_dq: float = 70
    good_composite: float = 60
    good_dq: float = 60
    average_composite: float = 50
    average_dq: float = 50
    weak_composite: float = 40
    weak_dq: float = 40


class RiskThresholds(BaseModel):
    critical_score: int = 8
    critical_any_critical: bool = True
    high_risk_score: int = 4
    caution_score: int = 2
    insufficient_data_dq: float = 30


class ConfidenceConfig(BaseModel):
    model: Literal["piecewise_linear", "logistic", "linear_cutoff"] = "piecewise_linear"
    eligibility_threshold: float = 25
    no_penalty_threshold: float = 80
    ramp_floor: float = 0.3
    logistic_k: float = 0.04
    logistic_midpoint: float = 50


class FlagSeverityConfig(BaseModel):
    severity_weights: dict[str, int] = Field(
        default_factory=lambda: {"LOW": 1, "MEDIUM": 2, "HIGH": 4, "CRITICAL": 8}
    )
    red_flag_severity: dict[str, str] = Field(
        default_factory=lambda: {
            "NEGATIVE_EQUITY": "CRITICAL",
            "COLLAPSING_REVENUE": "HIGH",
            "HIGH_LEVERAGE": "HIGH",
            "NEGATIVE_FCF": "HIGH",
            "DILUTION": "MEDIUM",
            "LOW_DATA_CONFIDENCE": "LOW",
        }
    )
    risk_thresholds: RiskThresholds = Field(default_factory=RiskThresholds)


class MomentumConfig(BaseModel):
    trajectory_anchors: list[str] = Field(
        default_factory=lambda: ["1Q", "2Q", "1Y", "1Y+1Q", "1Y+2Q", "2Y", "3Y"]
    )
    max_history_years: float = 3.0
    min_history_snapshots: int = 2
    # P1.2 additions:
    min_required_observations: int = 4
    threshold_improving: float = 3.0
    threshold_deteriorating: float = -3.0
    quadrant_quality_threshold: float = 60.0
    momentum_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "score_change_1q": 0.5,
            "score_change_1y": 0.3,
            "slope": 0.2,
        }
    )


class BenchmarkReliabilityBandsConfig(BaseModel):
    invalid_max_n: int = 2
    low_max_n: int = 5
    moderate_max_n: int = 10
    good_max_n: int = 20

    @model_validator(mode="after")
    def _ordered_partition(self) -> BenchmarkReliabilityBandsConfig:
        if not (
            0 <= self.invalid_max_n
            < self.low_max_n
            < self.moderate_max_n
            < self.good_max_n
        ):
            raise ValueError(
                "reliability bands must satisfy "
                "0 <= invalid_max_n < low_max_n < moderate_max_n < good_max_n"
            )
        return self


class BenchmarkReliabilityConfig(BaseModel):
    bands: BenchmarkReliabilityBandsConfig = Field(
        default_factory=BenchmarkReliabilityBandsConfig
    )
    min_reliability_for_best_in_class: str = "MODERATE"

    @field_validator("min_reliability_for_best_in_class")
    @classmethod
    def _valid_reliability_name(cls, v: str) -> str:
        from ..ranking.reliability import BenchmarkReliability

        if v not in BenchmarkReliability.__members__:
            raise ValueError(
                f"must be one of {list(BenchmarkReliability.__members__)}"
            )
        return v


class RankingFullConfig(RankingBaseConfig):
    groups: dict[str, GroupConfig]
    inverse_factors: list[str] = Field(default_factory=list)
    quality_thresholds: QualityThresholds = Field(default_factory=QualityThresholds)
    flags: FlagSeverityConfig = Field(default_factory=FlagSeverityConfig)
    confidence: ConfidenceConfig = Field(default_factory=ConfidenceConfig)
    momentum: MomentumConfig = Field(default_factory=MomentumConfig)
    benchmark_reliability: BenchmarkReliabilityConfig = Field(
        default_factory=BenchmarkReliabilityConfig
    )

    @field_validator("groups")
    @classmethod
    def _sum_weights(cls, groups: dict[str, GroupConfig]) -> dict[str, GroupConfig]:
        total = sum(g.weight for g in groups.values())
        if not (0.999 <= total <= 1.001):
            raise ValueError(f"group weights must sum to 1.0, got {total}")
        return groups

    def all_factor_names(self) -> list[str]:
        names: list[str] = []
        for group in self.groups.values():
            names.extend(f.name for f in group.factors)
        return names


# P2.2 — verified P1 status vocabulary (task spec R0). The single point
# where P1 status values are acknowledged for screen-condition validation;
# update only after vocabulary re-verification reports drift.
STATUS_VOCABULARY: dict[str, frozenset[str]] = {
    "quality_status": frozenset(
        {"EXCEPTIONAL", "EXCELLENT", "GOOD", "AVERAGE", "WEAK", "POOR",
         "INSUFFICIENT_DATA"}
    ),
    "risk_status": frozenset(
        {"CRITICAL", "HIGH_RISK", "CAUTION", "NORMAL", "INSUFFICIENT_DATA"}
    ),
    "quality_trend": frozenset(
        {"IMPROVING", "STABLE", "DETERIORATING", "INSUFFICIENT_HISTORY"}
    ),
    "quadrant": frozenset(
        {"HIGH_QUALITY_IMPROVING", "HIGH_QUALITY_DETERIORATING",
         "LOW_QUALITY_IMPROVING", "LOW_QUALITY_DETERIORATING",
         "INSUFFICIENT_HISTORY"}
    ),
    "investment_status": frozenset(
        {"EXCEPTIONAL", "GOOD", "WATCH", "WEAK", "HIGH_RISK",
         "INSUFFICIENT_DATA"}
    ),
    "fundamental_bucket": frozenset(
        {"TOP 1%", "TOP 5%", "TOP 10%", "TOP 20%", "MID",
         "BOTTOM 20%", "BOTTOM 10%", "BOTTOM 5%", "BOTTOM 1%"}
    ),
}

RELIABILITY_COLUMN_SUFFIX = "_benchmark_reliability"
BOOLEAN_SCREEN_COLUMNS = frozenset(
    {"best_in_sector", "best_in_industry", "best_in_peer_group", "eligible"}
)


def _is_boolean_screen_column(column: str) -> bool:
    return column in BOOLEAN_SCREEN_COLUMNS or column.endswith("_rank_meaningful")


class ScreenCondition(BaseModel):
    column: str
    op: Literal["==", "!=", ">=", ">", "<=", "<", "IN", "NOT IN"]
    value: Any = None
    value_from: str | None = None

    @model_validator(mode="after")
    def _validate_condition(self) -> ScreenCondition:
        if (self.value is None) == (self.value_from is None):
            raise ValueError(
                f"condition on '{self.column}': exactly one of "
                "'value' or 'value_from' must be set"
            )
        ordering = self.op in {">=", ">", "<=", "<"}
        membership = self.op in {"IN", "NOT IN"}

        if membership:
            if not isinstance(self.value, list) or not self.value:
                raise ValueError(
                    f"condition on '{self.column}': {self.op} requires a "
                    "non-empty list value"
                )
        elif isinstance(self.value, (list, dict, set)):
            raise ValueError(
                f"condition on '{self.column}': {self.op} requires a "
                "scalar value"
            )
        if self.column.endswith(RELIABILITY_COLUMN_SUFFIX):
            self._validate_reliability()
        elif _is_boolean_screen_column(self.column):
            if ordering or membership or not isinstance(self.value, bool):
                raise ValueError(
                    f"condition on boolean column '{self.column}': only "
                    "==/!= with a bool value is allowed"
                )
        elif self.column in STATUS_VOCABULARY:
            if ordering:
                raise ValueError(
                    f"condition on status column '{self.column}': ordering "
                    "ops are not allowed"
                )
            vals = self.value if isinstance(self.value, list) else [self.value]
            bad = [v for v in vals if v not in STATUS_VOCABULARY[self.column]]
            if bad:
                raise ValueError(
                    f"condition on '{self.column}': {bad} not in verified "
                    f"vocabulary {sorted(STATUS_VOCABULARY[self.column])}"
                )
        elif (
            ordering
            and self.value_from is None
            and (
                not isinstance(self.value, (int, float))
                or isinstance(self.value, bool)
            )
        ):
            raise ValueError(
                f"condition on '{self.column}': ordering op {self.op} "
                "requires a numeric value"
            )
        return self

    def _validate_reliability(self) -> None:
        from ..ranking.reliability import BenchmarkReliability

        if self.value_from is not None:
            if not self.value_from.startswith("benchmark_reliability."):
                raise ValueError(
                    f"condition on '{self.column}': value_from must reference "
                    "a benchmark_reliability.* path"
                )
            return
        vals = self.value if isinstance(self.value, list) else [self.value]
        bad = [v for v in vals if v not in BenchmarkReliability.__members__]
        if bad:
            raise ValueError(
                f"condition on '{self.column}': {bad} are not valid "
                f"BenchmarkReliability names {list(BenchmarkReliability.__members__)}"
            )


class ScreenConfig(BaseModel):
    description: str = ""
    logic: Literal["all", "any"] = "all"
    conditions: list[ScreenCondition] = Field(min_length=1)


class ScreensConfig(BaseModel):
    screens: dict[str, ScreenConfig] = Field(min_length=1)


class XBRLConceptConfig(BaseModel):
    concepts: list[str] = Field(..., min_length=1)
    fallback_keywords: list[str] = Field(default_factory=list)


class XBRLMapping(BaseModel):
    metrics: dict[str, XBRLConceptConfig]
