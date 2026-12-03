"""P4.0 — backtest orchestrator: folds -> train -> predict -> verify -> report.

AM18 cache contract: cache files store walk-forward predictions only.  All
reported metrics and portfolio simulations are recomputed fresh at consumption
time after applying the strict validation boundary mask (a row is validation
iff its label exit is strictly pre-holdout).  Cache schema/file names are
versioned so pre-AM18 metric-bearing caches cannot be mistaken for the new
contract.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .harness import label_window, folds, purge_train, assert_no_overlap
from .model import train_ridge, train_lgbm, ridge_alpha_cv
from .portfolio import simulate
from .prices import load_or_fetch_panel
from .residuals import load_sic_classification
from .verify import verify_all, weekly_ic

FEAT_EXCLUDE = {"date", "ticker"}
PREDICTION_CACHE_COLUMNS = ["date", "ticker", "pred"]
# The original v2 name was briefly used by cache files that still carried
# outcomes.  The strict tag intentionally invalidates those non-conforming
# files without requiring any manual parquet repair.
CACHE_VERSION = "v2_prediction_only_strict_am18"


def _load_matrix(cfg: dict, name: str) -> pd.DataFrame:
    return pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"][name])


def _cache_path(cfg: dict, horizon: int, label_col: str, model: str,
                cache_tag: str | None = None) -> Path:
    fstem = Path(cfg["paths"]["features"]).stem
    tag = f"_{cache_tag}" if cache_tag else ""
    return Path(cfg["paths"]["out_dir"]) / (
        f"backtest_cache_{CACHE_VERSION}_{horizon}_{model}_{label_col}_{fstem}{tag}.parquet"
    )


def _fresh(cfg: dict, cache: Path, horizon: int) -> bool:
    """Cache is fresh when newer than both input matrices."""
    if not cache.exists():
        return False
    import os
    cmt = os.path.getmtime(cache)
    for name in ["features", f"labels_{horizon}d"]:
        fp = Path(cfg["paths"]["out_dir"]) / cfg["paths"][name]
        if fp.exists() and os.path.getmtime(fp) > cmt:
            return False
    return True


def _cache_has_strict_prediction_schema(cache: Path) -> bool:
    """True only when the parquet columns are exactly date/ticker/pred."""
    try:
        import pyarrow.parquet as pq
        return list(pq.read_schema(cache).names) == PREDICTION_CACHE_COLUMNS
    except Exception:
        try:
            return list(pd.read_parquet(cache).columns) == PREDICTION_CACHE_COLUMNS
        except Exception:
            return False


def _training_signature(cfg: dict, horizon: int, label_col: str, model: str,
                        feature_subset: list[str] | None) -> str:
    """Cache-key signature for everything that changes predictions themselves."""
    import hashlib
    import json
    blob = json.dumps({
        "horizon": horizon, "label_col": label_col, "model": model,
        "feature_subset": feature_subset,
        "model_cfg": cfg.get("model"), "model_cv": cfg.get("model_cv"),
        "harness": cfg.get("harness"), "ridge_drop_disp": cfg.get("ridge_drop_disp", True),
    }, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _apply_feature_subset(feats: pd.DataFrame,
                          feature_subset: list[str] | None) -> pd.DataFrame:
    if feature_subset is None:
        return feats
    keep = ["date", "ticker"] + [c for c in feature_subset
                                 if c in feats.columns and c not in FEAT_EXCLUDE]
    return feats[keep]


def _compute_validation_metrics(cfg: dict, horizon: int, label_col: str,
                                pred_unmasked: pd.DataFrame, lab: pd.DataFrame,
                                feat_cols: list[str], sector_map: pd.Series,
                                imp_mean, fold_log: list[dict],
                                trading_days: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Apply AM18 strict boundary masking and compute all metrics fresh.

    Returns ``(pred_validation, weekly_validation, checks)``.  The unmasked
    cached frame contains prediction scores only; label outcomes are joined
    fresh here after the strict validation-boundary mask and no metric is ever
    computed from unmasked rows when a locked-holdout boundary exists.
    """
    from .experiments import holdout_start_date, preholdout_feat_mask

    holdout_start = holdout_start_date(lab["date"], cfg["harness"]["holdout_years"])
    if holdout_start is not None and len(pred_unmasked):
        vmask = preholdout_feat_mask(pred_unmasked["date"], horizon,
                                     trading_days, holdout_start)
        pred_scores = pred_unmasked[vmask.to_numpy()].copy()
    else:
        pred_scores = pred_unmasked.copy()

    # Cache bytes are prediction-only by contract.  Realized outcomes are
    # joined fresh from the labels parquet at metric time, never persisted in
    # the cache.  The join key is exactly the prediction row's feature date and
    # ticker, so no outcome information can cross rows or dates.
    outcome_cols = ["date", "ticker", "fwd_ret"]
    if label_col not in outcome_cols:
        outcome_cols.append(label_col)
    outcomes = lab[outcome_cols].copy()
    if label_col != "label_rank":
        outcomes = outcomes.rename(columns={label_col: "label_rank"})
    pred = pred_scores.merge(outcomes, on=["date", "ticker"], how="inner")

    weekly = simulate(horizon, pred[["date", "ticker", "pred"]],
                      lab, sector_map, cfg)
    cfg2 = dict(cfg)
    cfg2["portfolio"] = dict(cfg["portfolio"])
    cfg2["portfolio"]["cost_bps_per_side"] = cfg["portfolio"]["cost_bps_per_side"] * 2
    weekly2 = simulate(horizon, pred[["date", "ticker", "pred"]], lab, sector_map, cfg2)

    checks = verify_all(pred, weekly, imp_mean, feat_cols, weekly2, horizon=horizon)
    checks["horizon"] = horizon
    checks["folds"] = fold_log
    checks["holdout_start"] = str(holdout_start.date()) if holdout_start is not None else None
    checks["validation_rule"] = (
        "validation iff label exit is strictly before holdout_start; "
        "all metrics computed fresh after masking"
    )
    checks["n_pred_rows_unmasked"] = int(len(pred_unmasked))
    checks["n_pred_rows_validation"] = int(len(pred))
    checks["n_rows_dropped_holdout_boundary"] = int(len(pred_unmasked) - len(pred))
    checks["validation_feature_date_min"] = (str(pd.to_datetime(pred["date"]).min().date())
                                             if len(pred) else None)
    checks["validation_feature_date_max"] = (str(pd.to_datetime(pred["date"]).max().date())
                                             if len(pred) else None)
    checks["prediction_cache_schema"] = CACHE_VERSION

    # sensitivity: market-only label residualization (also masked through pred)
    if label_col == "label_rank" and "label_rank_mkt" in lab.columns and len(pred):
        ic_mkt = weekly_ic(
            pred.merge(lab[["date", "ticker", "label_rank_mkt"]], on=["date", "ticker"]),
            label_col="label_rank_mkt")
        checks["ic_mean_mkt_label"] = ic_mkt.mean()
        checks["ic_tstat_mkt_label"] = (ic_mkt.mean() / (ic_mkt.std() / np.sqrt(len(ic_mkt)))
                                        if len(ic_mkt) > 2 else np.nan)
    return pred, weekly, checks


def run_backtest(cfg: dict, horizon: int, label_col: str = "label_rank",
                 model: str = "lgbm", use_cache: bool = True,
                 feature_subset: list[str] | None = None,
                 cache_tag: str | None = None) -> dict:
    """Run one purged walk-forward backtest.

    ``feature_subset``/``cache_tag`` support R2.4 ablations without writing
    temporary feature matrices.  Cached bytes are unmasked validation-fold
    predictions only; metrics below are recomputed on every invocation, cache
    hit or miss, after the AM18 strict boundary mask.
    """
    cache = _cache_path(cfg, horizon, label_col, model, cache_tag=cache_tag)
    feats = _apply_feature_subset(_load_matrix(cfg, "features"), feature_subset)
    lab = _load_matrix(cfg, f"labels_{horizon}d")
    panel = load_or_fetch_panel(cfg)
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    sector_map = load_sic_classification().set_index("ticker")["sector"]

    cached = use_cache and _fresh(cfg, cache, horizon) and cache.with_suffix(".json").exists()
    train_sig = _training_signature(cfg, horizon, label_col, model, feature_subset)
    if cached:
        import json as _json
        try:
            _meta0 = _json.loads(cache.with_suffix(".json").read_text())
            cached = _meta0.get("training_signature") == train_sig
        except Exception:
            cached = False
    if cached and not _cache_has_strict_prediction_schema(cache):
        # Fail closed on any legacy/malformed cache that carries outcomes or
        # unexpected columns.  It is regenerated from training inputs rather
        # than partially trusted.
        cached = False
    importances = []
    fold_log = []
    feat_cols = [c for c in feats.columns if c not in FEAT_EXCLUDE]
    # P4.1 R1.4 — degenerate within-industry-constant context features are
    # excluded from the ridge feature set entirely (kept for lgbm pending R2.4)
    if model == "ridge" and cfg.get("ridge_drop_disp", True):
        feat_cols = [c for c in feat_cols if not c.endswith("_disp")]

    if cached:
        import json as _json
        pred_unmasked = pd.read_parquet(cache)
        pred_unmasked["date"] = pd.to_datetime(pred_unmasked["date"]).astype("datetime64[ns]")
        meta = _json.loads(cache.with_suffix(".json").read_text())
        fold_log = meta.get("fold_log", [])
        imp_cached = meta.get("importances")
        imp_mean = np.asarray(imp_cached) if imp_cached is not None else None
    else:
        df = feats.merge(lab, on=["date", "ticker"], how="inner").dropna(subset=[label_col])
        df = df.rename(columns={"date": "feat_date"})
        H = cfg["harness"]
        df = df[df["feat_date"] >= H["train_start"]]

        windows = label_window(df["feat_date"].unique(), trading_days, horizon)
        windows = windows.set_index("feat_date")
        dates = pd.DatetimeIndex(sorted(df["feat_date"].unique()))
        fold_defs = folds(dates, H["holdout_years"])

        preds = []
        for f in fold_defs:
            test = df[df["feat_date"].dt.year == f["test_year"]]
            train = df[df["feat_date"].dt.year.isin(f["train_years"])]
            t_entries = windows.loc[test["feat_date"].unique(), "entry"]
            t_exits = windows.loc[test["feat_date"].unique(), "exit"]
            test_window = (t_entries.min(), t_exits.max())
            tr, n_purged = purge_train(train, windows.reset_index(),
                                       test_window, horizon, trading_days)
            tw = windows.reindex(tr["feat_date"])
            assert_no_overlap(tw, test_window)

            Xtr = tr[feat_cols].to_numpy(float)
            ytr = tr[label_col].to_numpy(float)
            Xte = test[feat_cols].to_numpy(float)
            if model == "ridge":
                alpha = cfg["model"]["ridge_alpha"]
                cv_log = None
                if "model_cv" in cfg:
                    tr_cv = tr[["feat_date"] + feat_cols].copy()
                    tr_cv["__label__"] = ytr
                    alpha, cv_log = ridge_alpha_cv(
                        tr_cv, None, feat_cols, windows, trading_days, horizon,
                        cfg["model_cv"]["ridge_alpha_grid"],
                        cfg["model_cv"]["inner_folds"], purge_train)
                p = train_ridge(Xtr, ytr, Xte, alpha)
                imp = None
            else:
                cv_log = None
                p, imp = train_lgbm(Xtr, ytr, Xte, cfg["model"]["lgbm"])
                importances.append(imp)
            # Persistable fold output is prediction-only.  Training outcomes
            # remain in ``df`` for fitting, but they are not copied into the
            # cache payload; realized outcomes are re-joined at metric time.
            t = test[["feat_date", "ticker"]].copy()
            t = t.rename(columns={"feat_date": "date"})
            t["pred"] = p
            preds.append(t[PREDICTION_CACHE_COLUMNS])
            fold_log.append({"test_year": f["test_year"], "n_train": len(tr),
                             "n_test": len(test), "n_purged": n_purged,
                             "ridge_alpha": cv_log.get("chosen") if cv_log else None,
                             "ridge_alpha_scores": cv_log.get("alpha_scores") if cv_log else None})

        if preds:
            pred_unmasked = pd.concat(preds, ignore_index=True)
        else:
            pred_unmasked = pd.DataFrame(columns=PREDICTION_CACHE_COLUMNS)
        pred_unmasked = pred_unmasked[PREDICTION_CACHE_COLUMNS]
        imp_mean = np.mean(importances, axis=0) if importances else None

        if use_cache:
            import json as _json
            cache.parent.mkdir(parents=True, exist_ok=True)
            pred_unmasked.to_parquet(cache, index=False)
            cache.with_suffix(".json").write_text(_json.dumps(
                {"cache_schema": CACHE_VERSION,
                 "cache_payload": "unmasked_validation_fold_predictions_only",
                 "metrics_policy": "metrics are never cached; recomputed after AM18 mask",
                 "feature_columns": feat_cols,
                 "training_signature": train_sig,
                 "fold_log": fold_log,
                 "importances": (imp_mean.tolist() if imp_mean is not None else None)},
                default=str))

    pred, weekly, checks = _compute_validation_metrics(
        cfg, horizon, label_col, pred_unmasked, lab, feat_cols, sector_map,
        imp_mean, fold_log, trading_days)
    checks["model"] = model
    checks["cache_hit"] = bool(cached)
    return {"checks": checks, "pred": pred, "weekly": weekly,
            "pred_unmasked": pred_unmasked, "importances": imp_mean}
