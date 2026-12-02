"""P4.1 R5 — pre-registered experiments A/B/C with operationalized gates.

Gates are evaluated on validation folds only (2017-2024 walk-forward). The
locked holdout (2025-26) is touched at most once per the R5.5 hierarchy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .verify import weekly_ic, nw_tstat


# ---------- Experiment B: PCA residuals + OU/AR(1) s-scores ----------

def pca_residuals(ret: pd.DataFrame, n_factors: int) -> pd.DataFrame:
    """Eigenportfolio residualization: remove the first n_factors PCs of the
    return correlation structure (rolling, fitted on trailing window).

    ret: date x ticker daily returns. Returns date x ticker residuals.
    Rolling 120d covariance, recomputed every 5 days for tractability.
    """
    W = 120
    out = pd.DataFrame(np.nan, index=ret.index, columns=ret.columns)
    dates = ret.index
    for end in range(W, len(dates), 5):
        win = ret.iloc[end - W:end]
        valid = win.columns[win.notna().sum() >= W * 0.9]
        if len(valid) < n_factors + 10:
            continue
        X = win[valid].fillna(0.0).to_numpy()
        mu = X.mean(axis=0)
        Xc = X - mu
        # rank of the 120d-window covariance is at most W-1 — extract the top
        # eigenvectors from the thin SVD of Xc (T x N) instead of eigh on the
        # N x N covariance: O(T^2 N) instead of O(N^3), ~100x faster here
        U, sv, Vt = np.linalg.svd(Xc, full_matrices=False)
        top = Vt[-n_factors:].T  # N x n_factors principal directions
        # residualize each day in [end, end+5)
        for d in range(end, min(end + 5, len(dates))):
            r = ret.iloc[d][valid].fillna(0.0).to_numpy() - mu
            beta = top.T @ r
            resid = r - top @ beta
            out.iloc[d, out.columns.get_indexer(valid)] = resid
    return out


def ou_sscores(resid: pd.DataFrame, ar1_window: int) -> pd.DataFrame:
    """AR(1) fit on the cumulative residual -> s-score per (date, ticker).

    cum = cumulative sum of residuals over ar1_window; fit x_t = a + b x_{t-1};
    kappa = -log(b) (b in (0,1)); s = (x_t - equilibrium) / sigma_eq where
    equilibrium = a/(1-b), sigma_eq = resid_std / sqrt(1 - b^2).
    Half-life = ln2/kappa reported via the s-score frame attrs.
    """
    cum = resid.rolling(ar1_window, min_periods=ar1_window).sum()
    x = cum
    xl = cum.shift(1)
    rows = {}
    # vectorized per-column rolling AR(1): compute per ticker over the window end
    s_frames = {}
    xy = (x * xl).rolling(ar1_window, min_periods=ar1_window).mean()
    xx = (xl * xl).rolling(ar1_window, min_periods=ar1_window).mean()
    xm = x.rolling(ar1_window, min_periods=ar1_window).mean()
    xlm = xl.rolling(ar1_window, min_periods=ar1_window).mean()
    with np.errstate(invalid="ignore", divide="ignore"):
        b = (xy - xm * xlm) / (xx - xlm ** 2)
        a = xm - b * xlm
    valid = (b > 0) & (b < 1)
    eq = a / (1 - b).where(valid)
    e_resid = x - (a + b * xl)
    sig = e_resid.rolling(ar1_window, min_periods=ar1_window).std()
    sig_eq = sig / np.sqrt((1 - b ** 2).where(valid))
    s = ((x - eq) / sig_eq).where(valid)
    return -s   # negative convention: high positive s = overextended up = short signal


def per_trade_expectancy(trades: pd.DataFrame) -> dict:
    """R5.2 gate statistic — ratio of aggregate means (NOT mean of ratios).

    trades: one row per round-trip with net_bps, cost_bps columns.
    """
    if len(trades) < 1:
        return {"n_trades": 0, "gate_pass": False}
    mn = trades["net_bps"].mean()
    mc = trades["cost_bps"].mean()
    ratio = mn / mc if mc > 0 else np.nan
    # block bootstrap CI on the ratio-of-aggregate-means (weekly blocks)
    trades = trades.copy()
    trades["week"] = pd.to_datetime(trades["exit_date"]).dt.to_period("W")
    weeks = trades["week"].unique()
    rng = np.random.default_rng(0)
    boot = []
    for _ in range(500):
        samp = rng.choice(weeks, size=len(weeks), replace=True)
        sub = pd.concat([trades[trades["week"] == w] for w in samp])
        r = sub["net_bps"].mean() / max(sub["cost_bps"].mean(), 1e-12)
        boot.append(r)
    lo, hi = np.nanpercentile(boot, [2.5, 97.5]) if boot else (np.nan, np.nan)
    return {"n_trades": len(trades), "mean_net_bps": mn, "mean_cost_bps": mc,
            "ratio": ratio, "ci95": [lo, hi],
            "gate_pass": bool(ratio >= 3.0 and mn > 0) if np.isfinite(ratio) else False}


# ---------- Gate evaluation helpers ----------

def gate_a(ic_series: pd.Series, net_sharpe_2x: float, min_weeks: int) -> dict:
    """R5.1 gate: mean weekly Spearman IC >= 0.02 at primary horizon AND
    net Sharpe > 0 at 2x costs; min sample 100 weekly observations."""
    n = len(ic_series)
    ic_mean = ic_series.mean() if n else np.nan
    ok = (n >= min_weeks and np.isfinite(ic_mean) and ic_mean >= 0.02
          and np.isfinite(net_sharpe_2x) and net_sharpe_2x > 0)
    return {"ic_mean": ic_mean, "n_weeks": n, "net_sharpe_2x": net_sharpe_2x,
            "ic_tstat_nw": nw_tstat(ic_series, 5) if n > 8 else np.nan,
            "gate_pass": bool(ok)}


def gate_c(tercile_stats: pd.DataFrame, min_weeks: int) -> dict:
    """R5.3 gate: positive net alpha in at least one tercile at 1x ADV cost —
    mean net weekly return > 0 AND NW t-stat > 1.0 over >= 100 weeks."""
    passing = []
    for _, r in tercile_stats.iterrows():
        if (r.get("net_mean", 0) > 0 and r.get("nw_t", 0) > 1.0
                and r.get("n_weeks", 0) >= min_weeks):
            passing.append(int(r["tercile"]))
    return {"passing_terciles": passing, "gate_pass": len(passing) > 0}




# ---------- R5.5/AC10 — holdout discipline helpers ----------

def holdout_start_date(dates, holdout_years: int) -> pd.Timestamp | None:
    """First calendar day of the locked holdout: the last holdout_years
    calendar years present in the data are the locked window."""
    years = sorted(pd.Series(pd.to_datetime(pd.Series(dates))).dt.year.unique())
    if len(years) <= holdout_years:
        return None
    return pd.Timestamp(year=int(years[-holdout_years]), month=1, day=1)


def preholdout_feat_mask(feat_dates: pd.Series, horizon: int,
                         trading_days: pd.DatetimeIndex,
                         holdout_start: pd.Timestamp) -> pd.Series:
    """Validation discipline: a feature date is usable in validation only if
    its label EXIT (entry + horizon - 1 trading days) precedes the holdout.
    Any row whose realized label touches the locked window is excluded."""
    from .harness import label_window
    wins = label_window(pd.Series(pd.unique(pd.Series(feat_dates))), trading_days, horizon)
    wins = wins.set_index("feat_date")["exit"]
    ex = pd.Series(feat_dates).map(wins)
    return (ex < holdout_start).fillna(False)


def validation_sharpe_2x(weekly: pd.DataFrame) -> float:
    """Net Sharpe at 2x cost from a weekly book frame with ret_gross/cost."""
    g = weekly["ret_gross"].astype(float)
    net2 = g - weekly["cost"].astype(float) * 2.0
    return float(net2.mean() / net2.std() * np.sqrt(52)) if net2.std() > 0 else np.nan


def holdout_selection(gate_a_res: dict, gate_b_res: dict, gate_c_res: dict,
                      sharpe_a_2x: float, sharpe_b_2x: float) -> dict:
    """R5.5 deterministic hierarchy, exact spec ordering.

    Pool = {A, B}; C is diagnostic-only. Both pass -> validation net Sharpe
    @2x, tie -> A (lower turnover). C-only pass -> enriched negative write-up,
    no holdout. None pass -> negative result, no holdout. Non-finite Sharpes
    are treated as -inf so the comparison is total and deterministic (the
    previous NaN comparison made `sharpe_a >= sharpe_b` always False).
    """
    pa = bool(gate_a_res.get("gate_pass", False))
    pb = bool(gate_b_res.get("gate_pass", False))
    if pa and pb:
        sa = sharpe_a_2x if np.isfinite(sharpe_a_2x) else -np.inf
        sb = sharpe_b_2x if np.isfinite(sharpe_b_2x) else -np.inf
        sel = "A" if sa >= sb else "B"   # tie (incl. both -inf) -> A
        return {"selected": sel,
                "reason": f"both pass; validation net Sharpe @2x A={sa:.3f} vs B={sb:.3f}; "
                          f"{'tie -> A (lower turnover)' if sa == sb else 'higher Sharpe wins'}",
                "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    if pa:
        return {"selected": "A", "reason": "only A passes", "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    if pb:
        return {"selected": "B", "reason": "only B passes", "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    c_only = bool(gate_c_res.get("gate_pass", False))
    return {"selected": None, "touch_holdout": False,
            "reason": ("C-only pass — enriched negative result with liquidity findings"
                       if c_only else "no experiment passes — negative result"),
            "c_enrichment": c_only,
            "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}


def artifact_hashes(cfg: dict) -> dict:
    """R5.5(g) — artifact hashes recorded BEFORE the single holdout evaluation:
    config file, feature/label parquet checksums, code git SHA."""
    import hashlib
    import subprocess
    from pathlib import Path

    def sha256_file(p: Path) -> str | None:
        if not p.exists():
            return None
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    out = {}
    cfg_path = cfg.get("_config_path")
    if cfg_path and Path(cfg_path).exists():
        out["config_sha256"] = sha256_file(Path(cfg_path))
        out["config_path"] = str(cfg_path)
    else:
        out["config_sha256"] = hashlib.sha256(
            repr(sorted((str(k), str(v)) for k, v in cfg.items())).encode()).hexdigest()
        out["config_path"] = None
    outdir = Path(cfg["paths"]["out_dir"])
    for key, val in cfg["paths"].items():
        if key in ("out_dir",):
            continue
        if str(val).endswith(".parquet") and (key.startswith("labels") or key == "features"):
            out[f"{key}_sha256"] = sha256_file(outdir / val)
    try:
        out["git_sha"] = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            timeout=20).stdout.strip() or None
    except Exception:
        out["git_sha"] = None
    return out


# ---------- R5.4 verdict computation ----------

def compute_verdict(exp: dict) -> dict:
    """R5.4/R5.5 — verdict COMPUTED from experiment outcomes. Pure function of
    the experiments payload; used by report41 (no hard-coded verdict)."""
    sel = exp.get("selection") or {}
    ga = (exp.get("A") or {}).get("gate") or {}
    gb = (exp.get("B") or {}).get("gate") or {}
    gc = (exp.get("C") or {}).get("gate") or {}
    holdout = exp.get("holdout")
    selected = sel.get("selected")

    gates_line = (f"validation gates — A: {'PASS' if ga.get('gate_pass') else 'FAIL'} "
                  f"(IC {ga.get('ic_mean', float('nan')):.4f}, "
                  f"netSharpe@2x {ga.get('net_sharpe_2x', float('nan')):.2f}, "
                  f"n={ga.get('n_weeks', 0)}); "
                  f"B: {'PASS' if gb.get('gate_pass') else 'FAIL'} "
                  f"(ratio {gb.get('ratio', float('nan')):.2f}, trades {gb.get('n_trades', 0)}); "
                  f"C: {'PASS' if gc.get('gate_pass') else 'FAIL'} "
                  f"(passing terciles {gc.get('passing_terciles', [])})")

    if selected in ("A", "B"):
        verdict = "CONTINUE-PATH"
        body = (f"Experiment {selected} selected per the R5.5 deterministic hierarchy "
                f"({sel.get('reason')}). ")
        if holdout:
            body += (f"Single holdout evaluation (R5.5(g/h), artifact hashes recorded "
                     f"pre-evaluation): {holdout.get('summary', 'see machine payload')}. "
                     f"Holdout result is reported whatever it shows — including "
                     f"holdout-fails-validation.")
        else:
            body += "Holdout evaluation pending pipeline completion."
    elif sel.get("c_enrichment"):
        verdict = "NEGATIVE-RESULT-ENRICHED-C"
        body = ("No deployable experiment (A/B) passes its validation gate; only the "
                "liquidity/cost study C shows positive net alpha in at least one tercile. "
                "Per R5.5(b) the holdout is NOT evaluated. Enriched negative-result write-up: "
                "C's tercile findings document where the edge does/doesn't survive costs.")
    else:
        verdict = "NEGATIVE-RESULT"
        body = ("No experiment clears its pre-registered validation gate. Per R5.4 this is "
                "a valid completion: the documented negative result — what was measured, "
                "why it fails, what the measured caps imply — with redirect recommendation. "
                "The locked holdout was never evaluated.")
    return {"verdict": verdict, "gates_line": gates_line, "body": body,
            "selected": selected, "holdout_evaluated": bool(holdout)}
