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


def simulate_ou_trades(fridays: pd.DatetimeIndex, ss_fri: pd.DataFrame,
                       lab5: pd.DataFrame, dv: pd.DataFrame, cost_cfg: dict,
                       entry_thr: float, groups: pd.Series | None = None,
                       entry_dates: pd.DatetimeIndex | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Experiment B OU trading simulation with exact week alignment.

    AM19(a): a position opened at formation Friday F first earns the label row
    dated F — the entry week after F — and then earns exactly each subsequent
    entry-week label through the Friday on which the exit decision is made.
    The previous implementation waited one Friday and therefore skipped the
    first holding week while potentially incorporating a post-exit week.

    ``fridays`` is the decision/valuation timeline.  ``entry_dates`` may be a
    subset on which NEW positions may open; exit decisions still occur on the
    full timeline.  This distinction is required by AM18 at the holdout
    boundary: a valid entry dated late-December must be allowed to realize its
    fully pre-holdout exit week even when that exit Friday is itself invalid
    as a new formation date.

    Returns ``(trades, weekly)``.  ``cost_bps`` on a round trip is the sum of
    the entry and exit side costs at that name's own ADV.  The weekly frame is
    the documented equal-notional research approximation used only for the
    R5.5 validation Sharpe comparison, not for the expectancy gate.
    """
    entry_allowed = (set(pd.DatetimeIndex(entry_dates)) if entry_dates is not None
                     else set(pd.DatetimeIndex(fridays)))
    lab_idx = lab5.set_index(["date", "ticker"])["fwd_ret"]
    base = cost_cfg.get("base_bps", 5.0)
    k = cost_cfg.get("k_bps_adv_millions", 50.0)

    def adv_m(d, t, default=10.0) -> float:
        try:
            v = dv.loc[d, t] / 1e6
        except Exception:
            v = np.nan
        return float(v) if np.isfinite(v) and v > 0 else default

    trades = []
    weekly_rows = []
    positions: dict[str, dict] = {}
    fridays = pd.DatetimeIndex(fridays)
    for d in fridays:
        if d not in ss_fri.index:
            continue
        row = ss_fri.loc[d].dropna()
        if groups is not None:
            row = row[[t for t in row.index if (d, t) in groups.index]]
        sig = row[row.abs() > entry_thr]
        wk_cost = 0.0
        pos_rets = []

        # First complete the week that has just elapsed for every already-open
        # position.  `ret_date` is the formation date of that completed week;
        # after applying it, the next unfinished week is dated today (d).
        for t in list(positions):
            pos = positions[t]
            rd = pos.get("ret_date", pos["entry_date"])
            r = lab_idx.get((rd, t), np.nan)
            if np.isfinite(r):
                pos["cum"] = (1 + pos["cum"]) * (1 + pos["sign"] * r) - 1
                pos_rets.append(pos["sign"] * r)
            pos["ret_date"] = d

        # Exit decisions use today's trailing s-score after the completed week
        # has been credited, never before it.
        for t in list(positions):
            cur_s = row.get(t, np.nan)
            if not np.isfinite(cur_s) or np.sign(cur_s) != -positions[t]["sign"] or abs(cur_s) < 0.2:
                side_bps = base + k / max(adv_m(d, t), 0.1)
                cost_bps = positions[t].get("entry_side_bps", side_bps) + side_bps
                trades.append({"ticker": t, "exit_date": d,
                               "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                               "cost_bps": cost_bps})
                wk_cost += side_bps / 1e4
                del positions[t]

        # New positions are entered after today's close/formation decision;
        # their first return is the label dated today, realized by next Friday.
        for t, s in sig.items():
            if t not in positions and d in entry_allowed:
                side_bps = base + k / max(adv_m(d, t), 0.1)
                wk_cost += side_bps / 1e4
                positions[t] = {"sign": -np.sign(s), "entry_date": d,
                                "ret_date": d, "cum": 0.0,
                                "entry_side_bps": side_bps}

        n_open = max(len(positions), 1)
        gross = float(np.mean(pos_rets)) if pos_rets else 0.0
        weekly_rows.append({"date": d, "ret_gross": gross, "cost": wk_cost / n_open})

    # Force-close residual positions at the final simulated Friday.  No extra
    # forward week is invented for them.
    if len(fridays) and positions:
        d = fridays[-1]
        for t in list(positions):
            side_bps = base + k / max(adv_m(d, t), 0.1)
            cost_bps = positions[t].get("entry_side_bps", side_bps) + side_bps
            trades.append({"ticker": t, "exit_date": d,
                           "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                           "cost_bps": cost_bps})
        positions = {}
    return pd.DataFrame(trades), pd.DataFrame(weekly_rows)


ADV_FALLBACK_COUNT_KEYS = (
    "last_known_own_adv",
    "current_tercile_minimum",
    "universe_minimum",
    "minimum_cost_floor",
)


def adv_cost_for_trades_detailed(traded_notional: dict[str, float],
                                 adv_millions: pd.Series, cost_cfg: dict,
                                 fallback_adv: float | None = None,
                                 last_known_adv: dict[str, float] | pd.Series | None = None
                                 ) -> tuple[float, dict]:
    """AM19(b) exact ADV cost plus missing-ADV fallback audit.

    The missing-current-ADV policy is hierarchical and conservative:
    (1) the traded name's last-known own ADV (supplied by the caller and
    therefore trailing/no-lookahead), (2) the current-tercile minimum passed as
    ``fallback_adv``, (3) the contemporaneous universe minimum, and finally
    (4) the model's 0.1MM minimum-ADV floor.  Every use is counted by source.
    """
    base = cost_cfg.get("base_bps", 5.0)
    k = cost_cfg.get("k_bps_adv_millions", 50.0)
    adv = pd.Series(adv_millions, dtype=float)
    pos = adv[np.isfinite(adv) & (adv > 0)]
    universe_min = float(pos.min()) if len(pos) else np.nan
    counts = {key: 0 for key in ADV_FALLBACK_COUNT_KEYS}
    cost = 0.0
    n_missing = 0
    if last_known_adv is None:
        last_known_adv = {}
    for t, traded in (traded_notional or {}).items():
        a = float(adv.get(t, np.nan))
        if not np.isfinite(a) or a <= 0:
            n_missing += 1
            own = float(last_known_adv.get(t, np.nan))
            if np.isfinite(own) and own > 0:
                a = own
                counts["last_known_own_adv"] += 1
            elif fallback_adv is not None and np.isfinite(fallback_adv) and fallback_adv > 0:
                a = float(fallback_adv)
                counts["current_tercile_minimum"] += 1
            elif np.isfinite(universe_min) and universe_min > 0:
                a = universe_min
                counts["universe_minimum"] += 1
            else:
                a = 0.1
                counts["minimum_cost_floor"] += 1
        cost += abs(float(traded)) * (base + k / max(a, 0.1)) / 1e4
    return float(cost), {"n_traded_names": len(traded_notional or {}),
                         "n_missing_adv": int(n_missing),
                         "fallback_counts": counts,
                         "fallback_uses": int(sum(counts.values()))}


def adv_cost_for_trades(traded_notional: dict[str, float],
                        adv_millions: pd.Series, cost_cfg: dict,
                        fallback_adv: float | None = None) -> float:
    """AM19(b) — exact ADV-scaled cost of one rebalance.

    ``traded_notional`` is {ticker: absolute signed-weight change per unit
    book}; ``adv_millions`` is each ticker ADV in millions of dollars.  Cost is
    sum_i traded_i x (base + k / ADV_i), never turnover x a mean-ADV rate.
    This scalar compatibility wrapper uses the same missing-ADV hierarchy as
    the detailed implementation, without a last-known-own-ADV memory.
    """
    cost, _audit = adv_cost_for_trades_detailed(
        traded_notional, adv_millions, cost_cfg, fallback_adv=fallback_adv)
    return cost


def simulate_sw_with_trades(preds: pd.DataFrame, weekly_ret: pd.DataFrame,
                            groups: pd.Series, vol: pd.Series, beta: pd.Series,
                            cfg: dict, rebalance_every: int = 1) -> tuple[pd.DataFrame, dict]:
    """Score-weighted certified-book simulation plus per-name traded notional.

    This intentionally mirrors ``book.simulate_sw`` position-for-position
    (hysteresis, EMA, partial adjustment, certified QP target) while exposing
    the per-rebalance {ticker: traded notional} needed by AM19(b).  It is kept
    in experiments.py because book.py is outside the T23 registered edit
    scope; the two implementations must be kept synchronized if the certified
    book contract changes.
    """
    from .book import HysteresisState, score_weights

    P = cfg["portfolio"]
    cap = P["name_cap"]
    gross = P["gross"]
    lam = P.get("lambda_adjust", 1.0)
    hl = P.get("ema_half_life_weeks", 0.0)
    ema_reset_gap_weeks = P.get("ema_reset_gap_weeks", 4)
    alpha = 1.0 - 0.5 ** (1.0 / hl) if hl and hl > 0 else 1.0
    hyst = HysteresisState(P.get("entry_pct", 0.10), P.get("exit_pct", 0.35))

    lab = weekly_ret.set_index(["date", "ticker"])["fwd_ret"]
    positions: dict[str, float] = {}
    ema: dict[str, float] = {}
    last_seen: dict[str, pd.Timestamp] = {}
    weekly = []
    n_infeasible = 0
    n_rebalances = 0

    dates = sorted(preds["date"].unique())
    for i, d in enumerate(dates):
        g = preds[preds["date"] == d].set_index("ticker")["pred"]
        for t, s in g.items():
            if not np.isfinite(s):
                continue
            gap_weeks = ((pd.Timestamp(d) - pd.Timestamp(last_seen[t])).days / 7.0
                         if t in last_seen else np.inf)
            if t not in ema or (t in last_seen and gap_weeks > ema_reset_gap_weeks):
                ema[t] = s
            else:
                ema[t] = ema[t] + alpha * (s - ema[t])
            last_seen[t] = pd.Timestamp(d)
        do_rebalance = (i % rebalance_every == 0)
        traded: dict[str, float] = {}
        turnover = 0.0

        if do_rebalance:
            n_rebalances += 1
            sm = pd.Series({t: ema.get(t, np.nan) for t in g.index}).dropna()
            gm = pd.Series({t: groups.get((d, t), None) for t in sm.index})
            rdf = pd.DataFrame({"s": sm, "g": gm}).dropna()
            ranks = rdf.groupby("g")["s"].rank(pct=True) if len(rdf) else pd.Series(dtype=float)
            signs = hyst.update(ranks)
            elig = [t for t, sg in signs.items() if sg != 0.0 and t in sm.index]
            target = None
            if elig:
                sub = pd.DataFrame({
                    "s": sm.reindex(elig),
                    "g": [groups.get((d, t), None) for t in elig],
                    "v": [vol.get((d, t), np.nan) for t in elig],
                    "b": [beta.get((d, t), np.nan) for t in elig],
                }, index=elig).dropna()
                if len(sub) >= 10:
                    target, log = score_weights(
                        sub["s"], sub["g"], sub["v"], sub["b"], cap, gross,
                        max_iter=P.get("sw_cap_iterations", 25),
                        neut_tol=P.get("sw_neutrality_tol", 1e-6),
                        gross_tol=P.get("sw_gross_tol", 1e-9))
                    if target is None:
                        n_infeasible += 1
                else:
                    n_infeasible += 1
            else:
                n_infeasible += 1

            if target is not None:
                new_pos = dict(positions)
                allt = set(positions) | set(target.index)
                for t in allt:
                    tgt = float(target.get(t, 0.0))
                    cur = positions.get(t, 0.0)
                    newp = cur + lam * (tgt - cur)
                    if abs(newp) < 1e-12:
                        new_pos.pop(t, None)
                    else:
                        new_pos[t] = newp
                traded = {t: abs(new_pos.get(t, 0.0) - positions.get(t, 0.0))
                          for t in allt}
                traded = {t: v for t, v in traded.items() if v > 1e-14}
                turnover = float(sum(traded.values()))
                positions = new_pos

        gross_ret = sum(w * lab.get((d, t), 0.0) for t, w in positions.items())
        weekly.append({"date": d, "ret": gross_ret, "ret_gross": gross_ret,
                       "cost": 0.0, "turnover": turnover,
                       "n_positions": len(positions),
                       "traded_notional": traded})

    diag = {"n_infeasible_rebalances": n_infeasible,
            "n_rebalances": n_rebalances,
            "position_contract": "position-identical mirror of book.simulate_sw with traded_notional exposed"}
    return pd.DataFrame(weekly), diag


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


def validation_fold_years(dates, holdout_years: int,
                          train_start: str | pd.Timestamp | None = None) -> list[int]:
    """Outer walk-forward validation test years for experiment gate populations.

    This mirrors ``harness.folds`` after the harness ``train_start`` filter:
    the final ``holdout_years`` calendar years are locked, and the first
    testable year is train-only because it has no prior training year.  For
    2012-2026 labels, train_start=2016 and a two-year holdout this is exactly
    2017-2024.
    """
    from .harness import folds
    ds = pd.DatetimeIndex(pd.to_datetime(pd.Series(dates)).dropna().unique())
    if train_start is not None:
        ds = ds[ds >= pd.Timestamp(train_start)]
    if len(ds) == 0:
        return []
    return [int(f["test_year"]) for f in folds(ds, holdout_years)]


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
    # AM18: the persistent one-shot key must also change when the evaluation
    # code changes without a commit; a bare git SHA is blind to dirty working
    # trees.  Hash the small set of files implementing validation/holdout
    # accounting into the artifact-hash set.
    code_files = [
        "backtest.py", "diagnostics.py", "experiments.py", "pipeline41.py",
        "book.py", "model.py", "portfolio.py", "report41.py",
    ]
    ch = hashlib.sha256()
    code_dir = Path(__file__).resolve().parent
    for name in code_files:
        p = code_dir / name
        ch.update(name.encode())
        if p.exists():
            ch.update(p.read_bytes())
    out["evaluation_code_sha256"] = ch.hexdigest()
    return out


def holdout_hashset_key(artifact_hashset: dict, selected: str | None) -> str:
    """Canonical key for the persistent one-shot holdout register."""
    import hashlib
    import json
    blob = json.dumps({"artifacts": artifact_hashset, "selected": selected},
                      sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def _read_json_file(path: Path) -> dict:
    import json
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except Exception:
        return {}


def claim_holdout_once(path: Path, artifact_hashset: dict,
                       selected: str | None) -> dict:
    """AM18 persistent one-shot guard, claimed BEFORE holdout evaluation.

    The register is a run artifact keyed by the canonical artifact-hash set +
    selected experiment.  First use writes status=started before any holdout
    outcome is computed (so a crash cannot be retried silently).  A later
    invocation with the same key never re-evaluates: a completed recorded
    result is reused with explicit disclosure; an incomplete started/refused
    record is refused fail-closed.  A different artifact-hash set is a new key
    per the v12 adjudication.
    """
    import json
    key = holdout_hashset_key(artifact_hashset, selected)
    reg = _read_json_file(path)
    evals = reg.setdefault("evaluations", {})
    now = pd.Timestamp.now("UTC").isoformat()
    if key in evals:
        rec = evals[key]
        rec["repeat_invocations"] = int(rec.get("repeat_invocations", 0)) + 1
        rec["last_repeat_disclosed_at"] = now
        if rec.get("status") == "completed" and "holdout_result" in rec:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(reg, indent=2, default=str))
            return {"action": "reuse", "key": key, "record": rec,
                    "disclosure": "repeat invocation disclosed; recorded first-pass holdout result reused without a new evaluation"}
        rec["last_repeat_disclosed_at"] = now
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(reg, indent=2, default=str))
        return {"action": "refuse", "key": key, "record": rec,
                "disclosure": "repeat invocation within the same artifact-hash set refused (first evaluation did not complete cleanly)"}
    rec = {"status": "started", "selected": selected,
           "artifact_hashset": artifact_hashset,
           "artifact_hashset_key": key,
           "started_at": now, "repeat_invocations": 0}
    evals[key] = rec
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, indent=2, default=str))
    return {"action": "evaluate", "key": key, "record": rec}


def record_holdout_result(path: Path, key: str, result: dict) -> dict:
    """Mark a previously claimed one-shot holdout evaluation completed."""
    import json
    reg = _read_json_file(path)
    rec = reg.setdefault("evaluations", {}).get(key)
    if rec is None:
        raise RuntimeError(f"holdout register missing claimed key {key}")
    # JSON round-trip makes the persisted result exactly reproducible and
    # strips non-JSON scalar types without changing numeric values.
    safe_result = json.loads(json.dumps(result, default=str))
    rec["status"] = "completed"
    rec["completed_at"] = pd.Timestamp.now("UTC").isoformat()
    rec["holdout_result"] = safe_result
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, indent=2, default=str))
    return rec


# ---------- R5.4 verdict computation ----------

def compute_verdict(exp: dict) -> dict:
    """R5.4/R5.5 — verdict COMPUTED from experiment outcomes.

    AM19(c) fail-closed contract: empty, partial, malformed, or internally
    inconsistent payloads are INCOMPLETE.  For both-pass selections this
    verifier intentionally fails closed rather than silently correcting the
    input: the emitted selection must already match the deterministic
    higher-Sharpe/tie-to-A hierarchy, otherwise the payload is not certifiable.
    NEGATIVE-RESULT is reserved for a
    complete set of genuinely measured validation gate failures; it is never
    the default rendering of missing data.  A selected A/B experiment without
    its completed single-holdout record is likewise INCOMPLETE rather than a
    premature CONTINUE-PATH.
    """
    def incomplete(reasons: list[str]) -> dict:
        detail = "; ".join(reasons) if reasons else "missing experiments payload"
        return {"verdict": "INCOMPLETE", "gates_line": "validation gates — incomplete payload",
                "body": ("The experiments payload is absent, partial, malformed, or missing "
                         "a required final evaluation, so no affirmative/negative verdict is "
                         f"computed. Missing or invalid components: {detail}."),
                "selected": None, "holdout_evaluated": False,
                "incomplete_reasons": reasons}

    reasons: list[str] = []
    if not isinstance(exp, dict) or not exp:
        return incomplete(["experiments payload empty or not a mapping"])

    required_gate_keys = {
        "A": {"gate_pass", "ic_mean", "n_weeks", "net_sharpe_2x"},
        "B": {"gate_pass", "n_trades", "ratio"},
        "C": {"gate_pass", "passing_terciles"},
    }
    gates = {}
    for name, req in required_gate_keys.items():
        node = exp.get(name)
        gate = node.get("gate") if isinstance(node, dict) else None
        if not isinstance(gate, dict):
            reasons.append(f"experiment {name} gate missing/not a mapping")
            gate = {}
        else:
            missing = sorted(k for k in req if k not in gate)
            if missing:
                reasons.append(f"experiment {name} gate missing {missing}")
            if not isinstance(gate.get("gate_pass"), (bool, np.bool_)):
                reasons.append(f"experiment {name} gate_pass missing/non-boolean")
            numeric_req = req - {"gate_pass", "passing_terciles"}
            for k in sorted(numeric_req):
                if k in gate and not isinstance(gate.get(k), (int, float, np.number)):
                    reasons.append(f"experiment {name} gate field {k} non-numeric")
            central_measurements = {
                "A": {"ic_mean", "net_sharpe_2x"},
                "B": {"ratio"},
                "C": set(),
            }[name]
            for k in sorted(central_measurements):
                if (k in gate and isinstance(gate.get(k), (int, float, np.number))
                        and not np.isfinite(float(gate.get(k)))):
                    reasons.append(f"experiment {name} central gate measurement {k} non-finite")
            if name == "C" and "passing_terciles" in gate and not isinstance(gate.get("passing_terciles"), list):
                reasons.append("experiment C passing_terciles missing/non-list")
        gates[name] = gate
    ga, gb, gc = gates["A"], gates["B"], gates["C"]

    sel = exp.get("selection")
    if not isinstance(sel, dict) or "selected" not in sel or "touch_holdout" not in sel:
        reasons.append("R5.5 selection missing/malformed")
        sel = {}
    selected = sel.get("selected")
    holdout = exp.get("holdout")
    if selected not in ("A", "B", None):
        reasons.append(f"selection.selected has invalid value {selected!r}")
    if selected in ("A", "B"):
        if not sel.get("touch_holdout"):
            reasons.append("selection selects A/B but touch_holdout is false")
        if not isinstance(holdout, dict) or not holdout:
            reasons.append("selected experiment lacks completed holdout evaluation")
        else:
            hreq = {"A": {"n_test", "ic_mean", "net_sharpe_2x"},
                    "B": {"n_trades"}}[selected]
            hmissing = sorted(k for k in hreq if k not in holdout)
            if hmissing:
                reasons.append(f"holdout evaluation for {selected} missing {hmissing}")
        pa = bool(ga.get("gate_pass", False))
        pb = bool(gb.get("gate_pass", False))
        selected_pass = pa if selected == "A" else pb
        if not selected_pass:
            reasons.append(f"selection selects {selected}, whose validation gate did not pass")
        if pa != pb and selected != ("A" if pa else "B"):
            reasons.append("selection inconsistent with the deterministic single-pass hierarchy")
        if pa and pb:
            sharpe_keys = ["sharpe_a_2x", "sharpe_b_2x"]
            missing_sharpes = [k for k in sharpe_keys if k not in sel]
            if missing_sharpes:
                reasons.append(f"both-pass selection missing {missing_sharpes}")
            else:
                numeric_sharpes = all(
                    isinstance(sel.get(k), (int, float, np.number)) and
                    not isinstance(sel.get(k), (bool, np.bool_))
                    for k in sharpe_keys)
                if not numeric_sharpes:
                    reasons.append("both-pass selection Sharpe fields non-numeric")
                else:
                    sa = float(sel["sharpe_a_2x"])
                    sb = float(sel["sharpe_b_2x"])
                    sa_cmp = sa if np.isfinite(sa) else -np.inf
                    sb_cmp = sb if np.isfinite(sb) else -np.inf
                    expected = "A" if sa_cmp >= sb_cmp else "B"   # tie -> A
                    if selected != expected:
                        reasons.append(
                            "selection inconsistent with the deterministic both-pass "
                            f"Sharpe hierarchy (A={sa_cmp:.3f}, B={sb_cmp:.3f}, "
                            f"expected {expected})")
    elif selected is None:
        if sel.get("touch_holdout"):
            reasons.append("selection selects no experiment but touch_holdout is true")
        if isinstance(holdout, dict) and holdout:
            reasons.append("holdout payload present despite no selected experiment")
        if bool(ga.get("gate_pass", False)) or bool(gb.get("gate_pass", False)):
            reasons.append("selection selects none although an A/B validation gate passed")
    if reasons:
        return incomplete(reasons)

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
                f"({sel.get('reason')}). "
                f"Single holdout evaluation (R5.5(g/h), artifact hashes recorded "
                f"pre-evaluation): {holdout.get('summary', 'see machine payload')}. "
                f"Holdout result is reported whatever it shows — including "
                f"holdout-fails-validation.")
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
