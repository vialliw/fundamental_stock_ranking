"""P4.1 — remediation pipeline orchestrator.

Runs the R1-R5 sequence per spec sequencing: correctness rebuilds -> diagnostics
-> portfolio comparison -> PIT oracle -> experiments -> verdict report.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .prices import load_or_fetch_panel, pivot


def _out(cfg, name):
    return Path(cfg["paths"]["out_dir"]) / name


def _jsonable(obj):
    """Recursively convert pandas/numpy payloads to strict-JSON-safe values."""
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, np.generic):
        return _jsonable(obj.item())
    if isinstance(obj, np.ndarray):
        return [_jsonable(x) for x in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if hasattr(obj, "isoformat"):
        try:
            return obj.isoformat()
        except Exception:
            pass
    return str(obj)


def _write_json_artifact(cfg: dict, name: str, payload: dict) -> Path:
    """Write a small cross-invocation pipeline artifact as strict JSON."""
    path = _out(cfg, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(payload), indent=2, allow_nan=False),
                    encoding="utf-8")
    return path


def _write_backtest_artifact(cfg: dict, results: dict) -> Path:
    """Persist the corrected-backtest tables/checks needed by report41.

    The report tables are derivable entirely from ``checks``; keeping explicit
    row-oriented copies in the artifact makes the cross-invocation contract
    inspectable without trusting report rendering code.
    """
    rows = {}
    corrected_table = []
    validation_table = []
    bt_items = [(k, v) for k, v in results.items()
                if isinstance(k, tuple) and len(k) == 2 and isinstance(v, dict)]
    for (h, m), res in sorted(bt_items):
        if "checks" not in res:
            continue
        c = res["checks"]
        key = f"{h}|{m}"
        rows[key] = {"checks": c}
        corrected_table.append({
            "horizon": h, "model": m,
            "ic_mean": c.get("ic_mean"), "ic_tstat": c.get("ic_tstat"),
            "ic_tstat_nw": c.get("ic_tstat_nw"),
            "net_sharpe_1x": c.get("sharpe_1x"),
            "gross_sharpe": c.get("sharpe_gross"),
            "cost_drag_pct_yr": c.get("cost_drag_pct_yr"),
            "breakeven_cost_bps_side": c.get("breakeven_cost_bps_side"),
        })
        validation_table.append({
            "horizon": h, "model": m,
            "validation_feature_date_min": c.get("validation_feature_date_min"),
            "validation_feature_date_max": c.get("validation_feature_date_max"),
            "n_pred_rows_validation": c.get("n_pred_rows_validation"),
            "n_rows_dropped_holdout_boundary": c.get("n_rows_dropped_holdout_boundary"),
            "holdout_start": c.get("holdout_start"),
            "validation_rule": c.get("validation_rule"),
        })
    payload = {
        "artifact_schema": "p41_backtest_results_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "results": rows,
        "corrected_backtest_table": corrected_table,
        "validation_table": validation_table,
    }
    return _write_json_artifact(cfg, "backtest_results.json", payload)


def _write_portfolio_artifact(cfg: dict, portfolio: dict) -> Path:
    """Persist R3.6 old-vs-new comparison, validation window, and gross audit."""
    rows = {}
    for h, cmp_ in sorted((portfolio or {}).items()):
        if not isinstance(cmp_, dict):
            continue
        rows[str(h)] = {
            "old_book": cmp_.get("old_book"),
            "new_book": cmp_.get("new_book"),
            "new_book_diag": cmp_.get("new_book_diag"),
            "validation_window": cmp_.get("validation_window"),
            "achieved_gross_distribution": (
                cmp_.get("new_book_diag", {}).get("achieved_gross_distribution")
            ),
        }
    payload = {
        "artifact_schema": "p41_portfolio_comparison_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "portfolio": rows,
    }
    return _write_json_artifact(cfg, "portfolio_comparison.json", payload)


def run_pipeline41(cfg: dict, steps: list[str] | None = None) -> dict:
    """Full P4.1 sequence. steps=None runs everything in dependency order."""
    all_steps = ["rebuild", "backtest", "portfolio", "diagnostics",
                 "oracle", "knowledge_lag", "experiments", "report"]
    todo = steps or all_steps
    results = {}

    panel = load_or_fetch_panel(cfg)

    if "rebuild" in todo:
        print("[p41] rebuild: universe/residuals cached; rebuilding labels+features")
        from .features import build_features
        from .labels import build_labels
        labs = build_labels(cfg, panel)
        for h, df in labs.items():
            print(f"  labels_{h}d: {len(df)} rows")
        feats = build_features(cfg, panel)
        print(f"  features: {len(feats)} rows")

    if "backtest" in todo:
        from .backtest import run_backtest
        for h in cfg["labels"]["horizons"]:
            for m in ["lgbm", "ridge"]:
                res = run_backtest(cfg, h, model=m)
                c = res["checks"]
                print(f"  H{h} {m}: IC={c['ic_mean']:.4f} "
                      f"tNW={c.get('ic_tstat_nw', float('nan')):.2f} "
                      f"sharpe1x={c.get('sharpe_1x', float('nan')):.2f}")
                results[(h, m)] = res
        artifact = _write_backtest_artifact(cfg, results)
        print(f"  backtest artifact: {artifact}")

    if "portfolio" in todo:
        results["portfolio"] = run_portfolio_comparison(cfg, panel)
        artifact = _write_portfolio_artifact(cfg, results["portfolio"])
        print(f"  portfolio artifact: {artifact}")

    if "diagnostics" in todo:
        results["diagnostics"] = run_diagnostics(cfg, panel, results)

    if "oracle" in todo:
        results["oracle"] = run_oracle(cfg)

    if "knowledge_lag" in todo:
        results["knowledge_lag_sensitivity"] = run_knowledge_lag_sensitivity(cfg, panel)
        artifact = _write_json_artifact(
            cfg, "knowledge_lag_sensitivity.json", results["knowledge_lag_sensitivity"])
        print(f"  knowledge-lag sensitivity artifact: {artifact}")

    if "experiments" in todo:
        results["experiments"] = run_experiments(cfg, panel)

    if "report" in todo:
        from .report41 import write_report41
        out = write_report41(cfg, results)
        print(f"[p41] report: {out}")
        results["report_path"] = str(out)

    return results


def shift_effective_dates_one_trading_day(regime: pd.DataFrame,
                                          trading_days: pd.DatetimeIndex) -> pd.DataFrame:
    """Shift every regime effective_date to the next trading day.

    ``trading_days`` is the observed trading calendar of the universe price
    panel (not a weekday calendar).  Weekend/non-session effective dates map
    to the first following session; Friday therefore maps to Monday.  Dates
    shifted beyond the end of the observed calendar become NaT and are dropped
    because they cannot affect any asof state inside the panel.
    """
    out = regime.copy()
    if out.empty:
        return out
    cal = pd.DatetimeIndex(pd.to_datetime(trading_days)).unique().sort_values()
    if len(cal) == 0:
        raise ValueError("trading calendar is empty")
    vals = pd.to_datetime(out["effective_date"]).astype("datetime64[ns]")
    arr = cal.astype("datetime64[ns]").to_numpy()
    pos = np.searchsorted(arr, vals.to_numpy(), side="right")
    shifted = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    ok = pos < len(arr)
    shifted.loc[ok] = arr[pos[ok]]
    out["effective_date"] = shifted.to_numpy()
    out.attrs["n_shifted_beyond_calendar"] = int((~ok).sum())
    out = out.dropna(subset=["effective_date"])
    # Multiple adjacent session/weekend events can collapse onto the same next
    # session.  Regime rows are complete wide states, so the chronologically
    # last collapsed row is the state knowable at that session close.
    out = out.sort_values(["ticker", "effective_date"], kind="mergesort")
    out = out.drop_duplicates(["ticker", "effective_date"], keep="last")
    return out.reset_index(drop=True)


def build_features_with_regime_in_memory(cfg: dict, panel: pd.DataFrame,
                                         regime: pd.DataFrame) -> pd.DataFrame:
    """Build the production feature matrix in memory from a supplied regime.

    This mirrors ``features.build_features`` exactly, except that (a) the PIT
    regime is supplied rather than read from ``pit_regime.parquet`` and (b) no
    feature parquet or audit file is written.  It exists solely for the R4.2
    sensitivity run; production rebuilds continue to use ``build_features``.
    """
    from .features import WINDOWS, _ret_between, zscore_with_fallback
    from .mcap import (build_share_unit_factors, invalidation_mask,
                       pit_share_series, preferred_share_events, quantify_fallback,
                       unit_factor_matrix)
    from .pit import metrics_asof
    from .residuals import load_sic_classification
    from .universe import friday_grid

    F = cfg["features"]
    min_n = F["z_group_min_n"]
    close = pivot(panel, "Close")
    raw = pivot(panel, "RawClose")
    vol = pivot(panel, "Volume")
    ret = close.pct_change(fill_method=None)
    dollar_vol = raw * vol
    fridays = friday_grid(close.index)
    cls = load_sic_classification().set_index("ticker")

    feats = {
        "mom_12_1": _ret_between(close, *WINDOWS["mom_12_1"]),
        "mom_6_1": _ret_between(close, *WINDOWS["mom_6_1"]),
        "rev_1w": _ret_between(close, *WINDOWS["rev_1w"]),
        "rev_1m": _ret_between(close, *WINDOWS["rev_1m"]),
        "vol_20d": ret.rolling(20, min_periods=20).std(),
        "turnover_chg": dollar_vol.rolling(20).median() / dollar_vol.rolling(60).median(),
        "abnormal_vol": vol / vol.rolling(20).median(),
        "amihud": (ret.abs() / dollar_vol).rolling(20).mean(),
    }
    feats["vol_of_vol"] = feats["vol_20d"].rolling(60).std()

    rpath = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["residuals"]
    resid = pd.read_parquet(rpath)
    r = resid.set_index(["date", "ticker"])
    resid_mat = r["resid"].unstack()
    feats["idio_vol"] = resid_mat.rolling(20, min_periods=20).std()
    rz = r["resid_z"].unstack().reindex(close.index)
    rc5 = r["resid_cum5"].unstack().reindex(close.index)
    feats["resid_z"] = rz
    feats["resid_cum5"] = rc5

    raw_feats = {k: v.reindex(fridays) for k, v in feats.items()}
    pit = metrics_asof(regime, fridays).set_index(["date", "ticker"])
    px = raw.reindex(fridays).stack().rename("px")
    px.index.names = ["date", "ticker"]

    cfg_m = cfg.get("mcap", {})
    fb = quantify_fallback(regime, cfg_m)
    fallback_ok = not fb["fallback_rejected"]
    sh, tier, fdates = pit_share_series(regime, fridays, cfg_m, fallback_ok)
    so_events = preferred_share_events(regime, cfg_m, fallback_ok)
    upath = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["universe"]
    if upath.exists():
        active_universe_tickers = sorted(pd.read_parquet(upath)["ticker"].unique())
    else:
        active_universe_tickers = [c for c in close.columns if c != cfg["flight"]["market_ticker"]]
    factors, unval, _audit = build_share_unit_factors(
        so_events, fridays, cfg_m, active_universe_tickers=active_universe_tickers)
    common = [t for t in sh.columns if t in raw.columns]
    raw_f = raw.reindex(fridays)[common]
    sh_c = sh[common]
    fd_c = fdates[common]
    conv = unit_factor_matrix(factors, fridays, common)
    mcap_mat = sh_c * raw_f * conv
    inv = invalidation_mask(unval, fd_c, fridays).reindex(columns=common, fill_value=False)
    mcap_mat = mcap_mat.where(~inv)
    mcap = mcap_mat.stack().rename("mcap")
    mcap.index.names = ["date", "ticker"]
    mcap = mcap.reindex(pit.index)

    qual = pd.DataFrame(index=pit.index)
    qual["gross_profitability"] = pit["gross_profit_ttm"] / pit["total_assets"]
    qual["roe"] = pit["net_income_ttm"] / pit["equity"]
    qual["fcf_margin"] = (pit["ocf_ttm"] - pit["capex_ttm"]) / pit["revenue_ttm"]
    qual["earnings_yield"] = pit["net_income_ttm"] / mcap
    qual["book_price"] = pit["equity"] / mcap
    qual = qual.unstack("ticker")

    excl_sectors = set(cfg.get("pit_hardening", {}).get(
        "financial_sector_exclusions", ["Financials"]))
    if excl_sectors:
        fin_tickers = cls.index[cls["sector"].isin(excl_sectors)]
        for c in ["gross_profitability", "fcf_margin"]:
            if c in qual.columns.levels[0]:
                drop = [t for t in fin_tickers if t in qual[c].columns]
                if drop:
                    col = qual[c].copy()
                    col.loc[:, drop] = np.nan
                    qual[c] = col

    for c in qual.columns.levels[0]:
        raw_feats[c] = qual[c].reindex(close.columns, axis=1)

    z_feats = {k: zscore_with_fallback(v, cls, min_n).clip(-F["winsorize_z"], F["winsorize_z"])
               for k, v in raw_feats.items()}
    ind_map = cls["industry"]
    for k, v in raw_feats.items():
        ind = ind_map.reindex(v.columns).fillna("Unknown")
        disp = v.T.groupby(ind).std().T
        feats[f"{k}_disp"] = disp.loc[:, ind].set_axis(v.columns, axis=1)

    z_all = {**z_feats}
    for k, v in feats.items():
        if k.endswith("_disp"):
            z_all[k] = zscore_with_fallback(v, cls, min_n).clip(-F["winsorize_z"], F["winsorize_z"])

    out = (
        pd.concat(z_all, names=["feature"])
        .stack()
        .rename("value")
        .reset_index()
    )
    out.columns = ["feature", "date", "ticker", "value"]
    return out.pivot_table(index=["date", "ticker"], columns="feature", values="value").reset_index()


def _run_backtest_with_feature_matrix(cfg: dict, horizon: int, model: str,
                                      features: pd.DataFrame) -> dict:
    """Run the normal walk-forward harness against an in-memory feature matrix.

    Monkeypatching is deliberately local and restored in ``finally``.  The
    harness refits every fold exactly as production does; ``use_cache=False``
    prevents both reuse of stale production predictions and any cache write.
    """
    import stock_fundamental.statarb.backtest as bt

    real_load_matrix = bt._load_matrix

    def load_with_override(c: dict, name: str) -> pd.DataFrame:
        if name == "features":
            return features.copy()
        return real_load_matrix(c, name)

    bt._load_matrix = load_with_override
    try:
        return bt.run_backtest(cfg, horizon, model=model, use_cache=False)
    finally:
        bt._load_matrix = real_load_matrix


def run_knowledge_lag_sensitivity(cfg: dict, panel: pd.DataFrame) -> dict:
    """R4.2/AC8 — +1 trading-day knowledge-lag sensitivity for H5 lgbm.

    The sensitivity shifts the persisted regime effective dates one observed
    trading session later, rebuilds features strictly in memory, reruns the
    same purged walk-forward lgbm harness (therefore refitting every fold), and
    compares validation-masked mean weekly IC with the production baseline.  No
    production parquet/cache is rebuilt or overwritten.
    """
    from .backtest import run_backtest

    rpath = _out(cfg, "pit_regime.parquet")
    if not rpath.exists():
        raise FileNotFoundError(f"R4.2 sensitivity requires {rpath}")
    regime = pd.read_parquet(rpath)
    regime["effective_date"] = pd.to_datetime(regime["effective_date"])
    regime = regime.dropna(subset=["effective_date"]).reset_index(drop=True)
    # The universe trading calendar is the union of observed daily sessions
    # for universe-member tickers.  It is daily, unlike the weekly
    # universe-membership grid, so Friday -> Monday rather than Friday -> next
    # Friday.  If the universe file is unavailable in a synthetic harness, fall
    # back to the supplied panel's session calendar.
    upath = _out(cfg, cfg.get("paths", {}).get("universe", "universe.parquet"))
    dates_src = panel["Date"]
    if upath.exists() and "Ticker" in panel.columns:
        uni_tickers = set(pd.read_parquet(upath)["ticker"].unique())
        member_dates = panel.loc[panel["Ticker"].isin(uni_tickers), "Date"]
        if len(member_dates):
            dates_src = member_dates
    trading_days = pd.DatetimeIndex(sorted(pd.to_datetime(dates_src).unique()))
    shifted = shift_effective_dates_one_trading_day(regime, trading_days)
    n_beyond_calendar = int(shifted.attrs.get("n_shifted_beyond_calendar", 0))
    shifted = shifted.dropna(subset=["effective_date"]).reset_index(drop=True)

    baseline = run_backtest(cfg, 5, model="lgbm")
    shifted_features = build_features_with_regime_in_memory(cfg, panel, shifted)
    sens = _run_backtest_with_feature_matrix(cfg, 5, "lgbm", shifted_features)

    b = baseline["checks"]
    s = sens["checks"]
    ic_b = float(b.get("ic_mean", np.nan))
    ic_s = float(s.get("ic_mean", np.nan))
    delta = ic_s - ic_b
    out = {
        "artifact_schema": "p41_knowledge_lag_sensitivity_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "horizon": 5,
        "model": "lgbm",
        "lag_trading_days": 1,
        "shift_method": ("all pit_regime effective_date values advanced to the next "
                         "observed universe trading session; features rebuilt in memory; "
                         "no production parquet/cache writes"),
        "calendar": "union of observed daily sessions for universe-member tickers",
        "equivalence_regression": ("tests/unit/test_statarb_p41.py::"
                                   "test_r42_regime_shift_equals_ingestion_filed_shift"),
        "equivalence_note": ("Orchestrator-adjudicated equivalence is applied to the persisted wide "
                             "ffilled asof state. The parquet does not retain event provenance, so "
                             "all effective_date rows are shifted uniformly; the regression verifies "
                             "instant and TTM/amendment filed-event reconstruction on a synthetic grid."),
        "baseline": {
            "ic_mean": ic_b,
            "ic_tstat_nw": b.get("ic_tstat_nw"),
            "n_weeks": b.get("ic_n_weeks"),
            "n_pred_rows_validation": b.get("n_pred_rows_validation"),
            "validation_feature_date_min": b.get("validation_feature_date_min"),
            "validation_feature_date_max": b.get("validation_feature_date_max"),
            "cache_hit": bool(b.get("cache_hit", False)),
        },
        "shifted_plus_1d": {
            "ic_mean": ic_s,
            "ic_tstat_nw": s.get("ic_tstat_nw"),
            "n_weeks": s.get("ic_n_weeks"),
            "n_pred_rows_validation": s.get("n_pred_rows_validation"),
            "validation_feature_date_min": s.get("validation_feature_date_min"),
            "validation_feature_date_max": s.get("validation_feature_date_max"),
            "cache_hit": bool(s.get("cache_hit", False)),
        },
        "ic_delta_shifted_minus_baseline": delta,
        "ic_delta_definition": "shifted_plus_1d.ic_mean - baseline.ic_mean; negative means the slower knowledge assumption lowers measured IC",
        "n_regime_rows": int(len(regime)),
        "n_shifted_rows": int(len(shifted)),
        "n_rows_shifted_beyond_calendar_dropped": n_beyond_calendar,
        "feature_rows_in_memory": int(len(shifted_features)),
        "acceptance_time_uncertainty": ("Filed-date acceptance timing is uncertain because 8-K/news dissemination can precede "
                                        "the 10-Q/10-K filing timestamp.  This +1-session sensitivity is a deterministic "
                                        "conservative perturbation of that uncertainty, not a distribution estimate."),
    }
    print(f"  knowledge-lag +1d sensitivity: baseline IC={ic_b:.4f} "
          f"shifted IC={ic_s:.4f} delta={delta:+.4f}")
    return out


def run_portfolio_comparison(cfg: dict, panel: pd.DataFrame) -> dict:
    """R3.6 — same predictions through old book vs new score-weighted book."""
    from .backtest import run_backtest, _load_matrix
    from .book import simulate_sw
    from .groups import resolve_groups
    from .portfolio import simulate
    from .residuals import load_sic_classification

    out = {}
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    uni["date"] = pd.to_datetime(uni["date"]).astype("datetime64[ns]")
    cls = load_sic_classification().set_index("ticker")
    sector_map = cls["sector"]
    groups = resolve_groups(uni, cls, cfg.get("neutralization", {}).get("min_group_n", 5))

    resid = pd.read_parquet(_out(cfg, cfg["paths"]["residuals"]))
    resid["date"] = pd.to_datetime(resid["date"]).astype("datetime64[ns]")
    beta = resid.set_index(["date", "ticker"])["beta_m"]
    # trailing raw vol from residuals (20d idio vol as the scaling vol)
    rmat = resid.set_index(["date", "ticker"])["resid"].unstack()
    vol20 = rmat.rolling(20, min_periods=20).std().stack()
    vol20.index.names = ["date", "ticker"]

    for h in cfg["labels"]["horizons"]:
        lab = pd.read_parquet(_out(cfg, cfg["paths"][f"labels_{h}d"]))
        lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
        res = run_backtest(cfg, h, model="lgbm")
        preds = res["pred"][["date", "ticker", "pred"]]
        preds["date"] = pd.to_datetime(preds["date"]).astype("datetime64[ns]")

        # old book
        weekly_old = simulate(h, preds, lab, sector_map, cfg)
        # new score-weighted book — weekly continuous positions need weekly
        # returns: use the 5d labels regardless of horizon
        lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
        lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
        weekly_new, diag = simulate_sw(preds, lab5, groups, vol20, beta, cfg)

        def stats(wdf):
            r = wdf["ret"]
            g = wdf["ret_gross"] if "ret_gross" in wdf else r + wdf.get("cost", 0)
            return {
                "net_sharpe": float(r.mean() / r.std() * np.sqrt(52)) if r.std() > 0 else np.nan,
                "gross_sharpe": float(g.mean() / g.std() * np.sqrt(52)) if g.std() > 0 else np.nan,
                "ann_ret": float(r.mean() * 52),
                "turnover_wk": float(wdf["turnover"].mean()),
                "breakeven_bps_side": float(g.mean() / wdf["turnover"].mean() * 1e4)
                if wdf["turnover"].mean() > 0 else np.nan,
            }
        out[h] = {"old_book": stats(weekly_old), "new_book": stats(weekly_new),
                  "new_book_diag": {k: v for k, v in diag.items() if k != "iter_logs_tail"},
                  "weekly_new": weekly_new,
                  "validation_window": {
                      "holdout_start": res["checks"].get("holdout_start"),
                      "rule": res["checks"].get("validation_rule"),
                      "n_pred_rows_unmasked": res["checks"].get("n_pred_rows_unmasked"),
                      "n_pred_rows_validation": res["checks"].get("n_pred_rows_validation"),
                      "n_rows_dropped_holdout_boundary": res["checks"].get("n_rows_dropped_holdout_boundary"),
                  }}
        print(f"  H{h} books: old net={out[h]['old_book']['net_sharpe']:.2f} "
              f"new net={out[h]['new_book']['net_sharpe']:.2f} "
              f"(infeasible: {diag['n_infeasible_rebalances']})")
    return out


def run_diagnostics(cfg: dict, panel: pd.DataFrame, results: dict) -> dict:
    """R2 diagnostics battery (R2.1-R2.6)."""
    from .backtest import run_backtest, _load_matrix
    from .diagnostics import (FLOW_METRICS, build_inuniverse_factors, factor_regression,
                              failure_modes, ic_decay, jackknife_ic, liquidity_terciles,
                              overnight_intraday_ic, ttm_vintage_coverage,
                              turnover_distribution, within_sector_deciles)
    from .residuals import load_sic_classification

    out = {}
    # use the H5 lgbm model preds (recomputed if needed)
    res = results.get((5, "lgbm"))
    if res is None:
        res = run_backtest(cfg, 5, model="lgbm")
    # scores only — the backtest pred frame carries label columns that would
    # collide (suffix _x/_y) in every downstream merge with labels
    pred = res["pred"][["date", "ticker", "pred"]].copy()

    # R2.1 IC decay — the SAME fitted H5 model scores evaluated against each
    # horizon's labels (no retraining). Horizons 1/2/3/10d come from the aux
    # label build; horizons without labels report NaN explicitly.
    diag_cfg = cfg.get("diagnostics", {})
    decay_horizons = diag_cfg.get("ic_decay_horizons", [1, 2, 3, 5, 10, 20])
    labs = {}
    for h in sorted(set(decay_horizons) | {5, 20}):
        key = f"labels_{h}d"
        if key in cfg["paths"]:
            pth = _out(cfg, cfg["paths"][key])
            if pth.exists():
                labs[h] = pd.read_parquet(pth)
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    from .experiments import holdout_start_date
    all_label_dates = pd.concat([pd.Series(x["date"]) for x in labs.values()]) if labs else pd.Series(dtype="datetime64[ns]")
    holdout_start = holdout_start_date(all_label_dates, cfg["harness"]["holdout_years"])
    decay = ic_decay(pred, labs, decay_horizons,
                     trading_days=trading_days, holdout_start=holdout_start)
    out["ic_decay"] = decay.to_dict("records")
    n_missing = sum(1 for r in out["ic_decay"] if r["n_weeks"] == 0)
    print(f"  IC decay: {out['ic_decay']}")
    out["ic_decay_summary"] = (
        f"IC of the fitted H5 model against labels at {len(decay_horizons)} horizons; "
        f"missing-label horizons: {n_missing}. Half-life read: the horizon at which IC "
        f"halves vs the shortest horizon measures the harvestable decay.")

    # R2.2 overnight/intraday decomposition — wired into the diagnostics
    # artifact and report payloads.
    pred_oi = pred
    if holdout_start is not None:
        from .experiments import preholdout_feat_mask
        oi_h = diag_cfg.get("oi_horizon", 5)
        oim = preholdout_feat_mask(pred["date"], oi_h, trading_days, holdout_start)
        pred_oi = pred[oim.to_numpy()]
    on_intra = overnight_intraday_ic(pred_oi, panel, diag_cfg.get("oi_horizon", 5), trading_days)
    out["overnight_intraday"] = on_intra
    print(f"  overnight/intraday IC: {on_intra}")

    cls = load_sic_classification().set_index("ticker")
    lab5 = labs.get(5)
    feats = _load_matrix(cfg, "features")
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    uni["date"] = pd.to_datetime(uni["date"]).astype("datetime64[ns]")

    # AM16 — construct RAW economic characteristics independently of the
    # z-scored/clipped model feature matrix.  These are the only characteristic
    # inputs consumed by factor formation and raw-vol diagnostics.
    preg = _out(cfg, "pit_regime.parquet")
    pit_regime = pd.read_parquet(preg) if preg.exists() else None
    resid = pd.read_parquet(_out(cfg, cfg["paths"]["residuals"]))
    resid["date"] = pd.to_datetime(resid["date"]).astype("datetime64[ns]")
    fridays = pd.DatetimeIndex(sorted(uni["date"].unique()))
    from .diagnostics import (RAW_FUNDAMENTAL_FEATURES, RAW_RESIDUAL_FEATURES,
                              raw_characteristics)
    raw_chars = raw_characteristics(
        panel, pit_regime, resid, fridays, cfg=cfg,
        active_universe_tickers=sorted(uni["ticker"].unique()))
    out["raw_characteristics"] = {
        "definition": ("raw economic units: equity_ttm/mcap book-to-price, "
                       "net_income_ttm/equity ROE, price 12-1 momentum, trailing "
                       "20d residual idio_vol, split-unit-reconciled mcap; distinct "
                       "from clipped industry-z-scored model features"),
        "coverage_nonnull": {k: int(v.count().sum()) for k, v in raw_chars.items()},
    }

    # R2.3 within-sector vol-adjusted deciles — vol is RAW trailing residual
    # volatility, never the z-scored idio_vol model feature.
    if lab5 is not None:
        lab5 = lab5.copy()
        lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
        pred2 = pred.copy()
        pred2["date"] = pd.to_datetime(pred2["date"]).astype("datetime64[ns]")
        p2 = pred2.merge(lab5[["date", "ticker", "fwd_ret"]], on=["date", "ticker"])
        iv = raw_chars.get("idio_vol")
        vol_s = None
        if iv is not None and len(iv):
            vol_s = iv.stack()
            vol_s.index.names = ["date", "ticker"]
        ws = within_sector_deciles(p2, cls["sector"], vol=vol_s)
        out["within_sector_deciles"] = {
            "resid_mean": {int(k): float(v) for k, v in ws["resid_mean"].items() if np.isfinite(v)},
            "resid_voladj_mean": {int(k): float(v) for k, v in ws["resid_voladj_mean"].items() if np.isfinite(v)},
        }
        print(f"  within-sector vol-adjusted deciles: {out['within_sector_deciles']['resid_voladj_mean']}")

    # R2.4/AM20 — verbatim ablation battery on the same H5 validation protocol:
    # full, minus exact residual features (resid_z/resid_cum5/idio_vol), and
    # minus the five PIT fundamental features.  IC delta is defined as
    # full-minus-ablated (positive = the removed group contributed IC).
    all_feat_cols = [c for c in feats.columns if c not in ("date", "ticker")]
    abl = {"delta_definition": "ic_full - ic_ablated; positive means removed features contributed IC"}
    full_ic = res["checks"]["ic_mean"]
    abl["full"] = {"ic_mean": full_ic, "n_weeks": res["checks"].get("ic_n_weeks"),
                   "dropped_features": []}
    for key, drop in [
        ("minus_residual_features", RAW_RESIDUAL_FEATURES),
        ("minus_fundamentals", RAW_FUNDAMENTAL_FEATURES),
    ]:
        drop_present = [c for c in drop if c in all_feat_cols]
        subset = [c for c in all_feat_cols if c not in drop]
        r_ab = run_backtest(cfg, 5, model="lgbm", feature_subset=subset,
                            cache_tag="ablation_" + key)
        ic_ab = r_ab["checks"]["ic_mean"]
        abl[key] = {"ic_mean": ic_ab, "n_weeks": r_ab["checks"].get("ic_n_weeks"),
                    "dropped_features": drop_present,
                    "missing_features": [c for c in drop if c not in all_feat_cols],
                    "ic_delta_full_minus_ablated": full_ic - ic_ab,
                    "ic_delta": full_ic - ic_ab}
        print(f"  ablation {key}: IC={ic_ab:.4f} delta(full-ablated)={full_ic - ic_ab:+.4f}")
    out["ablation"] = abl

    # R2.4 ex-ante FF5+MOM+STR regression (all legs built in-universe from
    # raw formation-date characteristics; no model z-scores).
    facs = build_inuniverse_factors(panel, uni, cls, pit_regime=pit_regime,
                                    residuals=resid, cfg=cfg, raw_chars=raw_chars)
    out["factor_legs"] = list(facs.columns)
    out["factor_timing"] = ("rows indexed by formation Friday d; sorts use raw "
                            "characteristics knowable at d for returns over (d,d+5]")
    weekly = res.get("weekly")
    if weekly is not None and len(weekly) and len(facs):
        wr = weekly.set_index(pd.to_datetime(weekly["date"]))["ret_gross" if "ret_gross" in weekly else "ret"]
        out["factor_regression"] = factor_regression(wr, facs)
        print(f"  factor regression: legs={list(facs.columns)} "
              f"R2={out['factor_regression'].get('r2', float('nan')):.2f} "
              f"STR={out['factor_regression'].get('str_loading', float('nan')):.3f}")

    # R2.5 liquidity terciles — realized net alpha per tercile at ADV-scaled cost
    if lab5 is not None:
        raw = pivot(panel, "RawClose")
        vol = pivot(panel, "Volume")
        dv = (raw * vol).rolling(20, min_periods=20).median()
        p3 = pred2.merge(lab5[["date", "ticker", "label_rank", "fwd_ret"]],
                         on=["date", "ticker"], suffixes=("", "_l"))
        lt = liquidity_terciles(p3, dv, cfg.get("cost_model", {}))
        out["liquidity_terciles"] = lt.to_dict("records")
        print(f"  liquidity terciles: {out['liquidity_terciles']}")

    # R2.6 — failure modes, turnover distribution, jackknife IC stability
    if lab5 is not None:
        p4 = pred2.merge(lab5[["date", "ticker", "label_rank", "fwd_ret"]],
                         on=["date", "ticker"], suffixes=("", "_l"))
        out["jackknife_ic"] = jackknife_ic(p4)
        out["failure_modes"] = failure_modes(p4, weekly)
        print(f"  jackknife IC loo range: [{out['jackknife_ic'].get('loo_min'):.4f}, "
              f"{out['jackknife_ic'].get('loo_max'):.4f}] "
              f"sign-consistent={out['jackknife_ic'].get('sign_consistent')}")
    if weekly is not None and len(weekly):
        out["turnover_distribution"] = turnover_distribution(weekly)
        print(f"  turnover distribution: {out['turnover_distribution']}")

    # AM6/AM10 — direct/derived/mixed-vintage TTM component coverage is part
    # of the diagnostics battery and is consumed by report41's JSON artifact.
    from .pit import load_facts
    ph = cfg.get("pit_hardening", {})
    uni_tickers = sorted(pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))["ticker"].unique())
    flow_fact_map = {m: cfg["features"]["fact_map"][m] for m in FLOW_METRICS
                     if m in cfg["features"]["fact_map"]}
    facts = load_facts(flow_fact_map, uni_tickers,
                       knowledge_lag_days=ph.get("knowledge_lag_days", 0))
    out["vintage_coverage"] = ttm_vintage_coverage(
        facts, staleness_days=ph["ttm_staleness_days"])
    print(f"  vintage coverage: {out['vintage_coverage']}")
    return out


def run_oracle(cfg: dict) -> dict:
    """R4.1(b) — real-data oracle over the regime map."""
    from .features import build_features  # noqa: F401  (ensures regime exists)
    from .oracle import oracle_check
    from .pit import load_facts

    rpath = _out(cfg, "pit_regime.parquet")
    regime = pd.read_parquet(rpath)
    close_cols = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))["ticker"].unique().tolist()
    facts = load_facts(cfg["features"]["fact_map"], close_cols,
                       knowledge_lag_days=cfg.get("pit_hardening", {}).get("knowledge_lag_days", 0))
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    dates = pd.DatetimeIndex(sorted(pd.to_datetime(uni["date"]).unique()))
    oc = cfg.get("pit_hardening", {})
    # subsample dates for tractability — brute force is per-row python
    dates = dates[::max(1, len(dates) // 40)]
    out = oracle_check(facts, regime, dates,
                       oc.get("oracle_n_random", 100),
                       oc.get("oracle_n_targeted", 100),
                       staleness_days=oc["ttm_staleness_days"])
    print(f"  oracle: {out['n_checks']} checks, {out['n_mismatches']} mismatches "
          f"(halt={out['halt']})")
    (_out(cfg, "oracle_report.json")).write_text(json.dumps(out, indent=2, default=str))
    if out["halt"]:
        raise RuntimeError("P4.1 R4.1 oracle mismatch — milestone halted as defect; "
                           "see oracle_report.json")
    return out


def _holdout_eval_a(cfg: dict, cfg_a: dict, panel: pd.DataFrame,
                    holdout_start: pd.Timestamp, groups, vol20, beta,
                    lab5: pd.DataFrame,
                    feature_subset: list[str] | None = None) -> dict:
    """Single final holdout evaluation of experiment A's frozen configuration:
    one ridge fit on ALL pre-holdout rows (label exit strictly before the
    holdout), scored once on holdout feature dates. No re-tuning (R5.5(f))."""
    from .backtest import _load_matrix
    from .book import simulate_sw
    from .harness import label_window
    from .model import train_ridge
    from .verify import nw_tstat, weekly_ic

    feats = _load_matrix(cfg_a, "features")
    lab = _load_matrix(cfg_a, "labels_20d")
    df = feats.merge(lab, on=["date", "ticker"], how="inner").dropna(subset=["label_rank"])
    df = df.rename(columns={"date": "feat_date"})
    df = df[df["feat_date"] >= cfg["harness"]["train_start"]]
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    horizon = 20
    windows = label_window(pd.Series(df["feat_date"].unique()), trading_days, horizon)
    windows = windows.set_index("feat_date")
    ex = df["feat_date"].map(windows["exit"])
    train = df[(ex < holdout_start).fillna(False)]
    test = df[df["feat_date"] >= holdout_start]
    if len(train) < 500 or len(test) < 50:
        return {"summary": f"insufficient rows train={len(train)} test={len(test)}",
                "n_train": len(train), "n_test": len(test)}
    if feature_subset is not None:
        feat_cols = [c for c in feature_subset if c in feats.columns]
    else:
        feat_cols = [c for c in feats.columns if c not in ("date", "ticker")]
    if cfg.get("ridge_drop_disp", True):
        feat_cols = [c for c in feat_cols if not c.endswith("_disp")]
    p = train_ridge(train[feat_cols].to_numpy(float), train["label_rank"].to_numpy(float),
                    test[feat_cols].to_numpy(float), cfg["model"]["ridge_alpha"])
    pred = test[["feat_date", "ticker", "label_rank"]].rename(columns={"feat_date": "date"})
    pred["pred"] = p
    pred["date"] = pd.to_datetime(pred["date"]).astype("datetime64[ns]")
    ic = weekly_ic(pred)
    weekly, diag = simulate_sw(pred[["date", "ticker", "pred"]], lab5, groups, vol20, beta, cfg,
                               rebalance_every=cfg["experiments"]["a_rebalance_weeks"])
    from .experiments import validation_sharpe_2x
    r = weekly["ret"].astype(float)
    sharpe1 = float(r.mean() / r.std() * np.sqrt(52)) if len(r) > 4 and r.std() > 0 else np.nan
    sharpe2 = validation_sharpe_2x(weekly) if len(weekly) > 4 else np.nan
    icm = float(ic.mean()) if len(ic) else np.nan
    return {"n_train": int(len(train)), "n_test": int(len(test)),
            "ic_mean": icm,
            "ic_tstat_nw": float(nw_tstat(ic, 5)) if len(ic) > 8 else np.nan,
            "n_weeks": int(len(ic)),
            "net_sharpe_1x": sharpe1, "net_sharpe_2x": sharpe2,
            "n_infeasible": diag["n_infeasible_rebalances"],
            "summary": (f"holdout IC={icm:.4f} over {len(ic)} weeks, "
                        f"net Sharpe @1x={sharpe1:.2f} @2x={sharpe2:.2f}")}


def _holdout_eval_b(cfg: dict, panel: pd.DataFrame, holdout_start: pd.Timestamp,
                    s_score, dv, cm: dict) -> dict:
    """Single final holdout evaluation of experiment B's frozen configuration:
    the OU s-score trading simulation over holdout Fridays only (s-scores are
    trailing-window quantities — no lookahead)."""
    from .experiments import per_trade_expectancy

    from .experiments import simulate_ou_trades

    lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
    lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
    fridays = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    fridays = fridays[fridays >= holdout_start]
    thr = cfg["experiments"]["b_s_entry"]
    ss_fri = s_score.reindex(fridays, method="ffill", limit=5)
    trades_df, _weekly = simulate_ou_trades(fridays, ss_fri, lab5, dv, cm, thr)
    stats = per_trade_expectancy(trades_df) if len(trades_df) else {"n_trades": 0}
    stats["summary"] = (f"holdout trades={stats.get('n_trades', 0)} "
                        f"ratio={stats.get('ratio', float('nan')):.2f} "
                        f"mean_net_bps={stats.get('mean_net_bps', float('nan')):.1f}")
    return stats


def experiment_c_week_costs(dv_d: pd.Series, tercile: int,
                            traded_notional: dict[str, float], turnover: float,
                            cost_cfg: dict,
                            last_known_adv: dict[str, float] | pd.Series | None = None,
                            fallback_counts: dict[str, int] | None = None) -> tuple[float, float]:
    """Experiment C exact/audit cost for one week.

    Exact cost uses the traded name's own contemporaneous ADV for every
    position change, including holdover names that migrated out of this week's
    tercile.  If current ADV is absent, the conservative hierarchy is
    last-known own ADV (trailing only), then current-tercile minimum, then
    universe minimum.  ``fallback_counts`` is mutated with source counts when
    supplied.  Returns ``(exact_cost, mean_adv_cost_audit)`` in return units.
    """
    from .experiments import adv_cost_for_trades_detailed

    dv_d = pd.Series(dv_d).dropna()
    q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
    mem = q[q == tercile].index
    bucket_adv_millions = dv_d.reindex(mem) / 1e6
    universe_adv_millions = dv_d / 1e6
    bucket_pos = bucket_adv_millions[np.isfinite(bucket_adv_millions) &
                                     (bucket_adv_millions > 0)]
    bucket_min = float(bucket_pos.min()) if len(bucket_pos) else None

    exact_cost, adv_audit = adv_cost_for_trades_detailed(
        traded_notional or {}, universe_adv_millions, cost_cfg,
        fallback_adv=bucket_min, last_known_adv=last_known_adv)
    if fallback_counts is not None:
        for key, val in adv_audit["fallback_counts"].items():
            fallback_counts[key] = int(fallback_counts.get(key, 0)) + int(val)
    adv_mean = bucket_adv_millions.mean()
    adv_mean = adv_mean if np.isfinite(adv_mean) and adv_mean > 0 else 0.1
    mean_rate = (cost_cfg.get("base_bps", 5.0) +
                 cost_cfg.get("k_bps_adv_millions", 50.0) / max(adv_mean, 0.1)) / 1e4
    mean_cost_audit = float(turnover) * mean_rate
    return float(exact_cost), float(mean_cost_audit)


def experiment_c_cost_study(preds5: pd.DataFrame, lab5: pd.DataFrame,
                            groups: pd.Series, vol20: pd.Series, beta: pd.Series,
                            cfg0: dict, dv: pd.DataFrame, cm: dict) -> tuple[list[dict], dict]:
    """Run the production Experiment C tercile loop with exact ADV costs.

    This is deliberately a separately testable integration boundary: synthetic
    regression tests execute the same tercile membership, book-simulation,
    per-week traded-notional, and cost-application loop used by
    ``run_experiments`` rather than calling the scalar cost helper directly.
    """
    from .experiments import ADV_FALLBACK_COUNT_KEYS, simulate_sw_with_trades
    from .verify import nw_tstat

    dv_stack = dv.stack()
    dv_stack.index.names = ["date", "ticker"]
    # Last-known means strictly prior to the trade date.  ffill carries each
    # name's most recent observed trailing ADV forward; shift(1) excludes the
    # current row, so a suspended/missing current observation can never use
    # future information.
    dv_prior_known = dv.ffill().shift(1) / 1e6
    zero_counts = lambda: {key: 0 for key in ADV_FALLBACK_COUNT_KEYS}
    total_counts = zero_counts()
    terc_rows = []
    for terc in [1, 2, 3]:
        tparts = []
        fallback_counts = zero_counts()
        for d, g in preds5.groupby("date"):
            if d not in dv_stack.index.get_level_values(0):
                continue
            dv_d = dv_stack.loc[d].dropna()
            if len(dv_d) < 30:
                continue
            q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
            sel = set(q[q == terc].index)
            gg = g[g["ticker"].isin(sel)]
            if len(gg) >= 20:
                tparts.append(gg)
        if not tparts:
            terc_rows.append({"tercile": terc, "net_mean": np.nan, "nw_t": np.nan,
                              "n_weeks": 0,
                              "missing_adv_fallbacks": dict(fallback_counts),
                              "missing_adv_fallback_uses": 0})
            continue
        pt = pd.concat(tparts)
        wt, _diagt = simulate_sw_with_trades(pt, lab5, groups, vol20, beta, cfg0)
        rows = []
        for _, wrow in wt.iterrows():
            d = pd.Timestamp(wrow["date"])
            if d not in dv_stack.index.get_level_values(0):
                continue
            dv_d = dv_stack.loc[d].dropna()
            if len(dv_d) < 30:
                continue
            traded = wrow.get("traded_notional", {})
            if not isinstance(traded, dict):
                traded = {}
            try:
                prior_row = dv_prior_known.loc[d]
            except KeyError:
                prior_row = pd.Series(dtype=float)
            last_known = prior_row[np.isfinite(prior_row) & (prior_row > 0)].to_dict()
            # Exact cost uses the full contemporaneous universe ADV map, so a
            # holdover that migrated out of this tercile is still charged its
            # own ADV.  The mean-rate number is audit-only and never gated.
            exact_cost, mean_cost_audit = experiment_c_week_costs(
                dv_d, terc, traded, wrow["turnover"], cm,
                last_known_adv=last_known, fallback_counts=fallback_counts)
            net = wrow["ret_gross"] - exact_cost
            if np.isfinite(net):
                rows.append({"date": d, "net": float(net), "cost": float(exact_cost),
                             "mean_adv_cost_audit": float(mean_cost_audit),
                             "turnover": float(wrow["turnover"])})
        for key, val in fallback_counts.items():
            total_counts[key] += int(val)
        fallback_uses = int(sum(fallback_counts.values()))
        if rows:
            r = pd.Series([x["net"] for x in rows],
                          index=pd.DatetimeIndex([x["date"] for x in rows]))
            costs = np.array([x["cost"] for x in rows], dtype=float)
            audit_costs = np.array([x["mean_adv_cost_audit"] for x in rows], dtype=float)
            terc_rows.append({"tercile": terc, "net_mean": float(r.mean()),
                              "nw_t": float(nw_tstat(r, 5)) if len(r) > 8 else np.nan,
                              "n_weeks": int(len(r)),
                              "exact_cost_mean": float(costs.mean()),
                              "mean_adv_cost_audit_mean": float(audit_costs.mean()),
                              "cost_model": "sum_i traded_i x (base + k / ADV_i)",
                              "missing_adv_fallbacks": dict(fallback_counts),
                              "missing_adv_fallback_uses": fallback_uses})
        else:
            terc_rows.append({"tercile": terc, "net_mean": np.nan, "nw_t": np.nan,
                              "n_weeks": 0,
                              "missing_adv_fallbacks": dict(fallback_counts),
                              "missing_adv_fallback_uses": fallback_uses})
    audit = {
        "fallback_counts": total_counts,
        "fallback_uses": int(sum(total_counts.values())),
        "policy": {
            "order": ["traded name's last-known own ADV (strictly trailing, no lookahead)",
                      "current Experiment-C tercile minimum positive ADV",
                      "current observable-universe minimum positive ADV",
                      "0.1MM model minimum-ADV floor"],
            "rationale": "missing market data is charged conservatively rather than as average liquidity",
            "adv_units": "millions of dollars",
        },
    }
    return terc_rows, audit


def run_experiments(cfg: dict, panel: pd.DataFrame) -> dict:
    """R5 experiments A/B/C with pre-registered gates — validation folds only.

    AC10/R5.5: the locked holdout (final holdout_years calendar years) is
    excluded from ALL validation-fold evaluation: any feature row whose label
    exit window enters the holdout is dropped pre-evaluation, and experiment
    B/C simulations are truncated at the last fully-pre-holdout week. The
    holdout is evaluated at most once, after the deterministic R5.5 selection,
    with artifact hashes recorded first.
    """
    from .backtest import run_backtest, _load_matrix
    from .book import simulate_sw
    from .experiments import (artifact_hashes, claim_holdout_once, gate_a, gate_c,
                              holdout_selection, holdout_start_date, ou_sscores,
                              pca_residuals, per_trade_expectancy,
                              preholdout_feat_mask, record_holdout_result,
                              simulate_ou_trades, simulate_sw_with_trades,
                              validation_fold_years, validation_sharpe_2x)
    from .groups import resolve_groups
    from .residuals import load_sic_classification
    from .verify import nw_tstat, weekly_ic

    out = {}
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    uni["date"] = pd.to_datetime(uni["date"]).astype("datetime64[ns]")
    cls = load_sic_classification().set_index("ticker")
    groups = resolve_groups(uni, cls, cfg.get("neutralization", {}).get("min_group_n", 5))
    resid = pd.read_parquet(_out(cfg, cfg["paths"]["residuals"]))
    resid["date"] = pd.to_datetime(resid["date"]).astype("datetime64[ns]")
    beta = resid.set_index(["date", "ticker"])["beta_m"]
    rmat = resid.set_index(["date", "ticker"])["resid"].unstack()
    vol20 = rmat.rolling(20, min_periods=20).std().stack()
    vol20.index.names = ["date", "ticker"]
    lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
    lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
    min_weeks = cfg.get("experiments", {}).get("min_ic_weeks", 100)

    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    all_dates = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    holdout_start = holdout_start_date(all_dates, cfg["harness"]["holdout_years"])
    out["holdout_start"] = str(holdout_start.date()) if holdout_start is not None else None
    print(f"  holdout starts {out['holdout_start']} — validation evaluation excludes "
          f"any row whose label window enters the locked window")

    def mask_preholdout(pred_df: pd.DataFrame, horizon: int) -> pd.DataFrame:
        if holdout_start is None:
            return pred_df
        m = preholdout_feat_mask(pred_df["date"], horizon, trading_days, holdout_start)
        return pred_df[m.to_numpy()]

    # ---------- Experiment A — slow composite ----------
    slow_feats = {"mom_12_1", "mom_6_1", "gross_profitability", "roe", "fcf_margin",
                  "earnings_yield", "book_price"}
    feats = _load_matrix(cfg, "features")
    a_feature_subset = sorted(c for c in slow_feats if c in feats.columns)
    cfg_a = dict(cfg)
    cfg_a["paths"] = dict(cfg["paths"])
    res_a = run_backtest(cfg, 20, model="ridge",
                         feature_subset=a_feature_subset,
                         cache_tag="experiment_a")
    pred_a = res_a["pred"].copy()
    pred_a["date"] = pd.to_datetime(pred_a["date"]).astype("datetime64[ns]")
    n_pre_filter = len(pred_a)
    pred_a = mask_preholdout(pred_a, 20)
    print(f"  exp A validation discipline: dropped {n_pre_filter - len(pred_a)} rows "
          f"whose 20d label window enters the holdout")
    ic_a = weekly_ic(pred_a)
    preds_a = pred_a[["date", "ticker", "pred"]]
    weekly_a, diag_a = simulate_sw(preds_a, lab5, groups, vol20, beta, cfg,
                                   rebalance_every=cfg["experiments"]["a_rebalance_weeks"])
    if holdout_start is not None and len(weekly_a):
        wm = preholdout_feat_mask(weekly_a["date"], 5, trading_days, holdout_start)
        weekly_a = weekly_a[wm.to_numpy()]
    sharpe_a_2x = validation_sharpe_2x(weekly_a)
    ga = gate_a(ic_a, sharpe_a_2x, min_weeks)
    out["A"] = {"gate": ga, "n_infeasible": diag_a["n_infeasible_rebalances"]}
    print(f"  exp A: IC={ga['ic_mean']:.4f} sharpe2x={sharpe_a_2x:.2f} gate={ga['gate_pass']}")

    # R5.1 — 60d horizon reported but NOT gated
    p60 = _out(cfg, cfg["paths"].get("labels_60d", "labels_60d.parquet"))
    if p60.exists():
        res_a60 = run_backtest(cfg, 60, model="ridge",
                               feature_subset=a_feature_subset,
                               cache_tag="experiment_a")
        pred_a60 = res_a60["pred"].copy()
        pred_a60["date"] = pd.to_datetime(pred_a60["date"]).astype("datetime64[ns]")
        pred_a60 = mask_preholdout(pred_a60, 60)
        ic60 = weekly_ic(pred_a60)
        out["A"]["h60"] = {"ic_mean": float(ic60.mean()) if len(ic60) else np.nan,
                           "ic_tstat_nw": float(nw_tstat(ic60, 13)) if len(ic60) > 16 else np.nan,
                           "n_weeks": int(len(ic60)), "gated": False}
        print(f"  exp A 60d (reported, gate-free): IC={out['A']['h60']['ic_mean']:.4f} "
              f"n={out['A']['h60']['n_weeks']}")
    else:
        out["A"]["h60"] = {"error": "labels_60d.parquet absent — rebuild labels with aux_horizons"}
        print("  exp A 60d: labels_60d.parquet absent (pending labels rebuild)")

    # ---------- Experiment B — fast reversal (PCA/OU) ----------
    from .prices import pivot
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None).drop(columns=[cfg["flight"]["market_ticker"]], errors="ignore")
    print("  exp B: computing PCA residuals (this is slow)...")
    presid = pca_residuals(ret, cfg["experiments"]["b_pca_factors"])
    s_score = ou_sscores(presid, cfg["experiments"]["b_ar1_window"])
    thr = cfg["experiments"]["b_s_entry"]
    fridays_all = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    # Experiment gates are pooled over the outer walk-forward validation
    # folds, not over train-only history.  For production 2016-2026 data with
    # a two-year holdout this is exactly 2017-2024 before the strict boundary
    # mask is applied.
    val_years = set(validation_fold_years(fridays_all, cfg["harness"]["holdout_years"],
                                          cfg["harness"].get("train_start")))
    entry_fridays = fridays_all[fridays_all.year.isin(val_years)]
    fridays = entry_fridays
    if holdout_start is not None:
        vmask = preholdout_feat_mask(pd.Series(entry_fridays), 5, trading_days, holdout_start)
        entry_fridays = entry_fridays[vmask.to_numpy()]
        # AM18 exact row semantics: every valid pre-holdout label row must be
        # allowed to realize through its exit week.  Include decision Fridays
        # through the maximum valid label exit, while forbidding NEW entries on
        # dates whose own forward label enters the holdout.
        from .harness import label_window
        vwins = label_window(pd.Series(entry_fridays), trading_days, 5)
        if len(entry_fridays) and len(vwins) and vwins["exit"].notna().any():
            max_valid_exit = vwins["exit"].max()
            fridays = fridays_all[(fridays_all >= entry_fridays.min()) &
                                  (fridays_all <= max_valid_exit)]
        else:
            fridays = entry_fridays
    ss_fri = s_score.reindex(fridays, method="ffill", limit=5)
    dv = (pivot(panel, "RawClose") * pivot(panel, "Volume")).rolling(20, min_periods=20).median()
    cm = cfg.get("cost_model", {})
    # AM19(a): exact entry-week-through-exit-week accounting.  The shared
    # simulator credits the label dated at position entry as the first holding
    # week; NEW entries are strictly valid pre-holdout rows under AM18, while
    # the simulation timeline may include the boundary realization Friday so
    # their valid final pre-holdout week is not dropped.
    trades_df, weekly_b = simulate_ou_trades(fridays, ss_fri, lab5, dv, cm, thr,
                                             groups=groups, entry_dates=entry_fridays)
    exp_b = per_trade_expectancy(trades_df) if len(trades_df) else {"n_trades": 0, "gate_pass": False}
    exp_b["gate_pass"] = bool(exp_b.get("gate_pass") and exp_b["n_trades"] >= cfg["experiments"]["b_min_trades"])
    sharpe_b_2x = validation_sharpe_2x(weekly_b) if len(weekly_b) > 8 else np.nan
    out["B"] = {"gate": exp_b, "net_sharpe_2x": sharpe_b_2x,
                "n_validation_weeks": int(len(weekly_b)),
                "validation_fold_years": sorted(val_years),
                "entry_date_min": str(entry_fridays.min().date()) if len(entry_fridays) else None,
                "entry_date_max": str(entry_fridays.max().date()) if len(entry_fridays) else None,
                "simulation_timeline_max": str(fridays.max().date()) if len(fridays) else None}
    print(f"  exp B: trades={exp_b['n_trades']} ratio={exp_b.get('ratio', float('nan')):.2f} "
          f"sharpe2x={sharpe_b_2x:.2f} gate={exp_b['gate_pass']}")

    # ---------- Experiment C — liquidity/cost study ----------
    # certified-book (score-weighted) net alpha per ADV tercile at 1x exact
    # per-traded-name ADV-scaled cost on REALIZED position changes; validation
    # weeks only.  AM19(b) forbids the mean-ADV x turnover approximation.
    res5 = run_backtest(cfg, 5, model="lgbm")
    preds5 = res5["pred"][["date", "ticker", "pred"]].copy()
    preds5["date"] = pd.to_datetime(preds5["date"]).astype("datetime64[ns]")
    n5_pre = len(preds5)
    preds5 = mask_preholdout(preds5, 5)
    print(f"  exp C validation discipline: dropped {n5_pre - len(preds5)} rows "
          f"whose 5d label window enters the holdout")
    cfg0 = dict(cfg); cfg0["portfolio"] = dict(cfg["portfolio"])
    cfg0["portfolio"]["cost_bps_per_side"] = 0.0   # ADV-scaled cost applied per week below
    terc_rows, missing_adv_audit = experiment_c_cost_study(
        preds5, lab5, groups, vol20, beta, cfg0, dv, cm)
    gc = gate_c(pd.DataFrame(terc_rows), cfg["experiments"]["c_min_weeks"])
    out["C"] = {"gate": gc, "tercile_stats": terc_rows,
                "construction": "certified score-weighted book per tercile, net of exact "
                                "per-traded-name ADV-scaled cost on realized position changes, "
                                "validation weeks only",
                "missing_adv_audit": missing_adv_audit}
    print(f"  exp C: passing terciles={gc['passing_terciles']} gate={gc['gate_pass']}")

    # R5.5(g): the artifact-hash record needs the on-disk config file; the
    # conventional default path is used when the loader did not thread one.
    if "_config_path" not in cfg:
        from pathlib import Path as _P
        for cand in ["config/statarb.yaml"]:
            if _P(cand).exists():
                cfg["_config_path"] = cand
                break

    # ---------- R5.5 selection (deterministic, pre-registered) ----------
    sel = holdout_selection(ga, exp_b, gc, sharpe_a_2x, sharpe_b_2x)
    out["selection"] = sel
    print(f"  selection: {sel['selected']} — {sel['reason']}")

    # ---------- single holdout evaluation (persistent one-shot guard) ----------
    if sel.get("touch_holdout") and holdout_start is not None:
        # R5.5(g)/AM18: artifact hashes are recorded BEFORE evaluation in a
        # persistent run artifact.  A repeat invocation with the identical
        # artifact-hash key never re-scores the holdout: a clean first-pass
        # result is reused with disclosure; an incomplete first attempt is a
        # fail-closed refusal.
        hashes = artifact_hashes(cfg)
        out["artifact_hashes"] = hashes
        register_path = _out(cfg, "holdout_access_log.json")
        claim = claim_holdout_once(register_path, hashes, sel["selected"])
        rec = claim["record"]
        out["holdout_access_log"] = {
            "recorded_before_evaluation": True,
            "persistent_path": str(register_path),
            "artifact_hashset_key": claim["key"],
            "guard_action": claim["action"],
            "status": rec.get("status"),
            "started_at": rec.get("started_at"),
            "completed_at": rec.get("completed_at"),
            "selected": sel["selected"],
        }
        print(f"  artifact hashes recorded pre-holdout: git={hashes.get('git_sha')} "
              f"guard={claim['action']}")
        if claim["action"] == "evaluate":
            if sel["selected"] == "A":
                holdout_res = _holdout_eval_a(cfg, cfg_a, panel, holdout_start,
                                              groups, vol20, beta, lab5,
                                              feature_subset=a_feature_subset)
            else:
                holdout_res = _holdout_eval_b(cfg, panel, holdout_start, s_score, dv, cm)
            rec = record_holdout_result(register_path, claim["key"], holdout_res)
            out["holdout"] = holdout_res
            out["holdout_access_log"].update({"status": "completed",
                                              "completed_at": rec.get("completed_at")})
            print(f"  holdout ({sel['selected']}): {out['holdout'].get('summary')}")
        elif claim["action"] == "reuse":
            out["holdout"] = rec.get("holdout_result")
            out["holdout_access_log"].update({
                "status": "completed_reused_without_reevaluation",
                "repeat_disclosure": claim["disclosure"],
                "evaluation_count": 1,
            })
            print("  holdout repeat disclosed: reusing first-pass recorded result; "
                  "no new holdout evaluation performed")
        else:
            out["holdout"] = None
            out["holdout_guard_error"] = claim["disclosure"]
            out["holdout_access_log"].update({"status": "refused_repeat_incomplete",
                                              "repeat_disclosure": claim["disclosure"]})
            print(f"  holdout evaluation refused: {claim['disclosure']}")
    else:
        out["holdout"] = None
        out["holdout_access_log"] = {"recorded_before_evaluation": False,
                                     "reason": "no holdout evaluation — selection hierarchy "
                                               "did not select a deployable configuration"}
        print("  no holdout evaluation per R5.5 (locked window untouched)")

    (_out(cfg, "experiments_report.json")).write_text(
        json.dumps({k: v for k, v in out.items()}, indent=2, default=str))
    return out
