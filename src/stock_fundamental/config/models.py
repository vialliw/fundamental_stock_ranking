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
    # Retention: when true, each output-writing command deletes dated
    # artifacts strictly older than the date it just wrote — output/
    # retains only the latest set (reporting/housekeeping.py).
    prune_dated_outputs: bool = False
    cloud: CloudStorageConfig = Field(default_factory=CloudStorageConfig)


class AnalysisConfig(BaseModel):
    currency: str = "USD"
    annual_periods: int = 5
    quarterly_periods: int = 12
    min_historical_years: int = 5
    # P5-T2 R10: annual-duration eligibility window in days (53-week years
    # covered by the upper bound). A duration fact is annual-eligible only if
    # end_date - start_date is within [annual_min_days, annual_max_days] AND
    # its end_date equals the issuer's authoritative FY end (R11).
    annual_min_days: int = 300
    annual_max_days: int = 380


class RankingBaseConfig(BaseModel):
    winsorize_percentiles: WinsorizePercentiles
    missing_factor_policy: Literal["neutral", "exclude_factor", "penalize", "strict"] = "neutral"
    normalization: str = "cross_sectional_percentile"
    min_meaningful_group_size: int = 5
    methodology_version: str = "P0.x"


class LLMPackConfig(BaseModel):
    max_companies: int = 25
    include_all: bool = True


# ---- P3.1 market data (reconstruction contract) -------------------------

_EVENT_CLASS_VOCABULARY = frozenset(
    {
        "FORWARD_SPLIT", "REVERSE_SPLIT", "STOCK_DISTRIBUTION",
        "SPINOFF_DISTRIBUTION", "OTHER", "UNKNOWN",
    }
)


def _canonical_decimal_check(v: Any, field: str) -> Any:
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError(f"{field} must be a canonical decimal string")
    from decimal import Decimal, InvalidOperation

    try:
        d = Decimal(v)
    except InvalidOperation:
        raise ValueError(f"{field}: {v!r} is not a decimal")
    if d.is_nan() or d.is_infinite() or d < 0:
        raise ValueError(f"{field}: {v!r} must be a finite decimal >= 0")
    if "e" in v.lower() or v != format(d.normalize(), "f"):
        # canonical form only (no exponent, no trailing zeros)
        raise ValueError(f"{field}: {v!r} is not canonical decimal form")
    return v


class ReconstructionClassConfig(BaseModel):
    tolerance_abs: Any = None       # canonical decimal string or null
    tolerance_rel: Any = None
    calibration_version: str
    boundary_rule: str

    @field_validator("tolerance_abs", "tolerance_rel")
    @classmethod
    def _tol(cls, v):
        return _canonical_decimal_check(v, "tolerance")

    @field_validator("calibration_version")
    @classmethod
    def _cv(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("calibration_version must be non-empty")
        return v

    @field_validator("boundary_rule")
    @classmethod
    def _br(cls, v: str) -> str:
        if v != "ex_date_gt_price_date":
            raise ValueError(
                "boundary_rule must be 'ex_date_gt_price_date' "
                "(the (D,V] convention)"
            )
        return v


class ReconstructionConfig(BaseModel):
    reconstruction_version: str
    eligibility_rule_version: str
    qualified_classes: list[str]
    classes: dict[str, ReconstructionClassConfig]

    @field_validator("reconstruction_version", "eligibility_rule_version")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("reconstruction/eligibility rule version must be non-empty")
        return v

    @model_validator(mode="after")
    def _whitelist_consistent(self) -> "ReconstructionConfig":
        bad = [c for c in self.qualified_classes if c not in _EVENT_CLASS_VOCABULARY]
        if bad:
            raise ValueError(
                f"qualified_classes {bad} not in event vocabulary"
            )
        for c in self.qualified_classes:
            if c not in self.classes:
                raise ValueError(
                    f"qualified class {c} lacks a complete classes.{c} object"
                )
        return self


class MarketDataRateLimitConfig(BaseModel):
    requests_per_second: float
    max_retries: int
    backoff_seconds: float

    @field_validator("requests_per_second")
    @classmethod
    def _rps(cls, v: float) -> float:
        import math
        if not math.isfinite(v) or v <= 0:
            raise ValueError("rate_limit.requests_per_second must be a finite float > 0")
        return v

    @field_validator("max_retries")
    @classmethod
    def _mr(cls, v: int) -> int:
        if v < 0:
            raise ValueError("rate_limit.max_retries must be >= 0")
        return v

    @field_validator("backoff_seconds")
    @classmethod
    def _bo(cls, v: float) -> float:
        import math
        if not math.isfinite(v) or v < 0:
            raise ValueError("rate_limit.backoff_seconds must be a finite float >= 0")
        return v


class MarketDataConfig(BaseModel):
    provider: str
    history_years: int
    max_price_lag_days: int
    provider_timeout_s: float
    upsert_chunk_rows: int
    progress_every_tickers: int
    outage_probe_n: int
    outage_min_attempts: int
    max_failure_rate: float
    # Width of the bounded parallel fetch pool used by run_prices — the
    # per-call fetch_workers kwarg overrides this value.
    fetch_workers: int = 4
    rate_limit: MarketDataRateLimitConfig
    reconstruction: ReconstructionConfig

    @field_validator("provider")
    @classmethod
    def _provider_registered(cls, v: str) -> str:
        from ..marketdata.provider import registered_provider_names

        if v not in registered_provider_names():
            raise ValueError(
                f"market_data.provider {v!r} is not a registered "
                f"provider (known: {registered_provider_names()})"
            )
        return v

    @field_validator("history_years")
    @classmethod
    def _hy(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("market_data.history_years must be an integer > 0")
        return v

    @field_validator("max_price_lag_days")
    @classmethod
    def _mpl(cls, v: int) -> int:
        if v < 0:
            raise ValueError("market_data.max_price_lag_days must be >= 0")
        return v

    @field_validator("provider_timeout_s")
    @classmethod
    def _pt(cls, v: float) -> float:
        import math
        if not math.isfinite(v) or v <= 0:
            raise ValueError("market_data.provider_timeout_s must be a finite float > 0")
        return v

    @field_validator("upsert_chunk_rows")
    @classmethod
    def _ucr(cls, v: int) -> int:
        if v < 1:
            raise ValueError("market_data.upsert_chunk_rows must be >= 1")
        return v

    @field_validator("progress_every_tickers")
    @classmethod
    def _pet(cls, v: int) -> int:
        if v < 1:
            raise ValueError("market_data.progress_every_tickers must be >= 1")
        return v

    @field_validator("outage_probe_n")
    @classmethod
    def _opn(cls, v: int) -> int:
        if v < 1:
            raise ValueError("market_data.outage_probe_n must be >= 1")
        return v

    @field_validator("outage_min_attempts")
    @classmethod
    def _oma(cls, v: int) -> int:
        if v < 1:
            raise ValueError("market_data.outage_min_attempts must be >= 1")
        return v

    @field_validator("max_failure_rate")
    @classmethod
    def _mfr(cls, v: float) -> float:
        import math
        if not math.isfinite(v) or not (0.0 <= v < 1.0):
            raise ValueError(
                "market_data.max_failure_rate must satisfy 0.0 <= v < 1.0"
            )
        return v

    @field_validator("fetch_workers")
    @classmethod
    def _fw(cls, v: int) -> int:
        if not 1 <= v <= 16:
            raise ValueError("market_data.fetch_workers must be in [1, 16]")
        return v


class ValuationMetricConfig(BaseModel):
    """P3.3 per-metric relative-valuation declaration (frozen fields)."""

    direction: str
    weight: float
    dimension: str

    @field_validator("direction")
    @classmethod
    def _direction(cls, v: str) -> str:
        if v not in ("lower_is_cheaper", "higher_is_cheaper"):
            raise ValueError(
                "valuation.metrics.<m>.direction must be "
                "lower_is_cheaper or higher_is_cheaper"
            )
        return v

    @field_validator("dimension")
    @classmethod
    def _dimension(cls, v: str) -> str:
        if v not in ("peer_group", "industry"):
            raise ValueError(
                "valuation.metrics.<m>.dimension must be "
                "peer_group or industry"
            )
        return v

    @field_validator("weight")
    @classmethod
    def _weight(cls, v: float) -> float:
        if not (v > 0):
            raise ValueError("valuation.metrics.<m>.weight must be > 0")
        return v


class ValuationConfig(BaseModel):
    enabled: bool = True
    price_source: str
    issuer_classes_path: str
    fact_adjudications_path: str = "config/fact_adjudications.yaml"
    exchange_calendar: str = "XNYS"
    metrics: dict[str, ValuationMetricConfig]
    min_coverage: float = 0.5
    min_benchmark_observations: int = 5
    min_reliability_for_value_trap: str = "MODERATE"

    @model_validator(mode="after")
    def _frozen_metric_key_set(self) -> ValuationConfig:
        from ..valuation.reasons import RELATIVE_METRIC_NAMES

        expected = set(RELATIVE_METRIC_NAMES)
        actual = set(self.metrics)
        if actual != expected:
            raise ValueError(
                "valuation.metrics keys must be exactly "
                f"{sorted(expected)}; missing={sorted(expected - actual)} "
                f"extra={sorted(actual - expected)}"
            )
        return self

    @field_validator("min_coverage")
    @classmethod
    def _min_coverage(cls, v: float) -> float:
        if not (0.0 < v <= 1.0):
            raise ValueError("valuation.min_coverage must satisfy 0 < v <= 1")
        return v

    @field_validator("min_benchmark_observations")
    @classmethod
    def _min_benchmark_observations(cls, v: int) -> int:
        if v < 1:
            raise ValueError("valuation.min_benchmark_observations must be >= 1")
        return v

    @field_validator("min_reliability_for_value_trap")
    @classmethod
    def _min_reliability_for_value_trap(cls, v: str) -> str:
        from ..ranking.reliability import BenchmarkReliability

        if v not in BenchmarkReliability.__members__:
            raise ValueError(
                f"must be one of {list(BenchmarkReliability.__members__)}"
            )
        return v

    @field_validator("price_source")
    @classmethod
    def _price_source(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("valuation.price_source must be non-empty")
        return v

    @field_validator("issuer_classes_path")
    @classmethod
    def _issuer_classes_path(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("valuation.issuer_classes_path must be non-empty")
        return v

    @field_validator("exchange_calendar")
    @classmethod
    def _calendar_resolvable(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("valuation.exchange_calendar must be non-empty")
        try:
            import exchange_calendars as xc

            xc.get_calendar(v)
        except Exception as exc:  # noqa: BLE001 - config gate must name the key
            raise ValueError(
                f"valuation.exchange_calendar {v!r} does not resolve to a "
                f"working exchange calendar: {exc}"
            ) from exc
        return v


class AppConfig(BaseModel):
    sec: SECConfig
    storage: StorageConfig
    analysis: AnalysisConfig
    ranking: RankingBaseConfig
    llm_pack: LLMPackConfig = Field(default_factory=LLMPackConfig)
    market_data: MarketDataConfig | None = None
    valuation: ValuationConfig | None = None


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
            # P3.4: valuation.* roots admitted so the VALUE_TRAP reliability
            # gate can single-source valuation.min_reliability_for_value_trap;
            # the resolved value is member-name-validated at engine
            # construction (screens.py).
            if self.value_from.split(".", 1)[0] not in (
                "benchmark_reliability",
                "valuation",
            ):
                raise ValueError(
                    f"condition on '{self.column}': value_from must reference "
                    "a benchmark_reliability.* or valuation.* path"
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
    normalization_mode: Literal["first_match", "dedicated_all_explicit"] = "first_match"

    @model_validator(mode="after")
    def _dedicated_mode_contract(self) -> "XBRLConceptConfig":
        if self.normalization_mode == "dedicated_all_explicit" and self.fallback_keywords:
            raise ValueError(
                "normalization_mode='dedicated_all_explicit' requires "
                "fallback_keywords to be empty"
            )
        return self


class XBRLMapping(BaseModel):
    metrics: dict[str, XBRLConceptConfig]

    def dedicated_metric_names(self) -> list[str]:
        return [
            name
            for name, cfg in self.metrics.items()
            if cfg.normalization_mode == "dedicated_all_explicit"
        ]
