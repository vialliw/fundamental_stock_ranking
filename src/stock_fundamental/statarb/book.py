"""P4.1 R3 — score-proportional portfolio construction.

Construction order per spec amendments AM2/AM9:
  (a) demean continuous score within each G(.,D) group (shared resolution, R1.5)
  (b) scale inversely by trailing vol
  (c) normalize that target direction to the gross budget, then solve one exact
      convex QP minimizing distance to it subject simultaneously to zero-sum-
      per-G, beta orthogonality, hard per-name caps, and the gross budget
  (d) certify constraint violations <= 1e-8 per rebalance.  Projection may
      under-fill gross when caps/neutrality bind; under-fill is accepted and
      reported as gross_ratio, not treated as infeasible.  AM12 adjudicates
      gross as a risk cap, not a deployment target; the certified achieved-
      gross distribution is disclosed rather than iteratively rescaled.
      Infeasible means an empty feasible set or solver failure only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-9


def _linear_project(w: np.ndarray, A: np.ndarray) -> np.ndarray:
    """Exact Euclidean projection of w onto {x : A x = 0}."""
    if A.size == 0:
        return w
    M = A @ A.T
    Minv = np.linalg.pinv(M)
    return w - A.T @ (Minv @ (A @ w))


def _clip(w: np.ndarray, cap: float) -> np.ndarray:
    return np.clip(w, -cap, cap)


def _solve_constrained_qp(target: np.ndarray, A: np.ndarray, cap: float,
                          gross: float) -> tuple[np.ndarray | None, dict]:
    """Solve the amended R3.1 convex QP for one target vector.

    minimize_w ||w - target||^2 subject to A w = 0, |w_i| <= cap, and
    sum_i |w_i| <= gross.  cvxpy/Clarabel is deterministic for a fixed input;
    OSQP (polished) is the fallback.  No projection iteration, projection-search, or
    approximate constraint acceptance is involved in the construction path.
    """
    import cvxpy as cp

    n = len(target)
    w = cp.Variable(n)
    constraints = [w <= cap, w >= -cap, cp.norm1(w) <= gross]
    if A.size:
        constraints.insert(0, A @ w == 0)
    prob = cp.Problem(cp.Minimize(cp.sum_squares(w - target)), constraints)
    attempts = [
        (cp.CLARABEL, {"tol_gap_abs": 1e-10, "tol_gap_rel": 1e-10,
                       "tol_feas": 1e-10, "max_iter": 200}),
        (cp.OSQP, {"eps_abs": 1e-9, "eps_rel": 1e-9, "max_iter": 100000,
                   "polish": True, "verbose": False}),
    ]
    last_error = None
    for solver, opts in attempts:
        try:
            prob.solve(solver=solver, **opts)
        except Exception as exc:  # solver unavailable/numerical failure -> fallback
            last_error = str(exc)
            continue
        if w.value is not None and prob.status in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):
            out = np.asarray(w.value, dtype=float).reshape(-1)
            out[np.abs(out) < 1e-13] = 0.0
            return out, {"solver": str(solver), "solver_status": prob.status,
                         "objective": float(prob.value)}
        last_error = f"{solver}: status {prob.status}"
    return None, {"solver": None, "solver_status": "failed", "solver_error": last_error}


def exact_constrained_weights(w0: np.ndarray, A: np.ndarray, cap: float,
                              gross: float, max_iter: int = 2000,
                              gross_tol: float = 1e-9) -> tuple[np.ndarray | None, dict]:
    """Exact convex-QP construction required by spec amendments AM2/AM9.

    AM9 target normalization: the inverse-vol score direction is scaled to the
    gross budget BEFORE projection, target = w0 * (G_target / ||w0||_1).  The
    resulting convex QP is solved once — no continuation ladder, bisection, or
    project-then-scale step.  Constraints can make the optimum under-fill the
    gross budget; that under-fill is a valid certified outcome and is reported
    through gross_ratio.  None is returned only for a zero input direction or
    solver failure/non-convergence.
    """
    info = {"qp_solves": 0, "target_gross": float(gross)}
    g0 = float(np.abs(w0).sum())
    if g0 < EPS:
        return None, {**info, "reason": "zero input vector"}
    target = np.asarray(w0, dtype=float) * (float(gross) / g0)

    wq, qinfo = _solve_constrained_qp(target, A, cap, gross)
    info["qp_solves"] = 1
    info.update(qinfo)
    if wq is None:
        return None, {**info, "reason": "convex QP solver failed"}

    achieved = float(np.abs(wq).sum())
    info["achieved_gross"] = achieved
    info["gross_ratio"] = achieved / float(gross) if gross > 0 else np.nan
    info["target_l1"] = float(np.abs(target).sum())
    return wq, info


def constraint_matrix(groups: np.ndarray, beta: np.ndarray) -> np.ndarray:
    """Rows: one per group (signed-sum-zero constraints) + beta orthogonality."""
    uniq = sorted(pd.unique(groups))
    G = np.zeros((len(uniq), len(groups)))
    for i, g in enumerate(uniq):
        G[i, groups == g] = 1.0
    rows = [G]
    if beta is not None and np.isfinite(beta).all() and np.abs(beta).sum() > EPS:
        rows.append(beta.reshape(1, -1))
    return np.vstack(rows)


def score_weights(score: pd.Series, group: pd.Series, vol: pd.Series,
                  beta: pd.Series, cap: float, gross: float,
                  max_iter: int = 25, neut_tol: float = 1e-6,
                  gross_tol: float = 1e-9) -> tuple[pd.Series | None, dict]:
    """Score-proportional weights for one rebalance date.

    score/group/vol/beta: aligned ticker-indexed series. Returns (weights,
    diagnostics); weights=None when infeasible.
    """
    df = pd.concat({"s": score, "g": group, "v": vol, "b": beta}, axis=1).dropna()
    log = {"n_names": len(df), "iterations": 0, "infeasible": False,
           "infeasible_reason": None, "violations": {}}
    if len(df) < 10:
        log["infeasible"] = True
        log["infeasible_reason"] = "too few names"
        return None, log

    # AM9: cap-limited under-fill is feasible and reportable.  There is no
    # structural "cannot hit gross" rejection here; the homogeneous constraint
    # set still contains feasible books (including the zero book), and the exact
    # QP decides the closest implementable target.
    # (a) demean within group
    df["sd"] = df["s"] - df.groupby("g")["s"].transform("mean")
    # (b) inverse-vol scale
    v = df["v"].where(df["v"] > EPS)
    df["w0"] = df["sd"] / v
    df = df.dropna(subset=["w0"])
    df = df[df["w0"] != 0.0]
    if df.empty:
        log["infeasible"] = True
        log["infeasible_reason"] = "no nonzero demeaned scores"
        return None, log

    # Raw s_vol vector proportional to demeaned/vol-scaled score.  AM9 scales
    # this exact vector by one common L1 scalar inside exact_constrained_weights;
    # applying separate long/short scalars here would change the target direction.
    w = df["w0"].to_numpy().copy()
    pos = w > 0
    neg = w < 0
    if pos.sum() == 0 or neg.sum() == 0:
        log["infeasible"] = True
        log["infeasible_reason"] = "single-sided book"
        return None, log

    groups = df["g"].to_numpy()
    beta = df["b"].to_numpy()
    A = constraint_matrix(groups, beta)

    # AM2 exact convex QP: all constraints imposed simultaneously.
    w_exact, info = exact_constrained_weights(w, A, cap, gross)
    log.update({f"exact_{k}": v for k, v in info.items()})
    if w_exact is None:
        log["infeasible"] = True
        log["infeasible_reason"] = info.get("reason", "exact construction failed")
        return None, log
    log["gross_ratio"] = float(info.get("gross_ratio", np.nan))
    log["achieved_gross"] = float(info.get("achieved_gross", np.nan))
    log["target_gross"] = float(gross)

    # terminal certification (structural, but asserted per spec R3.1(g)).
    # Gross is an inequality budget: overfill is a violation; under-fill is the
    # AM9-accepted projection outcome and is reported through gross_ratio.
    ng = len(pd.unique(groups))
    viol_group = float(np.abs(A[:ng] @ w_exact).max()) if len(A) else 0.0
    viol_beta = float(np.abs(beta @ w_exact)) if len(A) > ng else 0.0
    viol_cap = float(np.abs(w_exact).max() - cap)
    viol_gross = float(max(np.abs(w_exact).sum() - gross, 0.0))
    log["violations"] = {"group": viol_group, "beta": viol_beta,
                         "cap": viol_cap, "gross": viol_gross,
                         "gross_underfill": float(max(gross - np.abs(w_exact).sum(), 0.0))}
    cert_tol = min(float(neut_tol), 1e-8)
    if not (viol_group <= cert_tol and viol_beta <= cert_tol
            and viol_cap <= 1e-9 and viol_gross <= max(gross_tol, 1e-8)):
        log["infeasible"] = True
        log["infeasible_reason"] = "terminal certification failed"
        return None, log

    return pd.Series(w_exact, index=df.index), log


class HysteresisState:
    """P4.1 R3.2 — position-state hysteresis bands.

    enter when |score rank| inside entry_pct tail; exit only when rank leaves
    exit_pct tail. Acts on position state, replacing the v7 rank-change gate.
    Ranks are pct ranks within the rebalance date's full cross-section (1 = best).
    """

    def __init__(self, entry_pct: float, exit_pct: float):
        self.entry_pct = entry_pct
        self.exit_pct = exit_pct
        self.positions: dict[str, float] = {}   # ticker -> sign (+1/-1)

    def update(self, ranks: pd.Series) -> dict[str, float]:
        """ranks: pct rank (0..1, 1 = top score) per ticker for this date.
        Returns target sign per ticker after hysteresis."""
        out = {}
        for t, r in ranks.items():
            held = self.positions.get(t, 0.0)
            if held > 0:
                out[t] = 1.0 if r >= 1.0 - self.exit_pct else 0.0
            elif held < 0:
                out[t] = -1.0 if r <= self.exit_pct else 0.0
            else:
                if r >= 1.0 - self.entry_pct:
                    out[t] = 1.0
                elif r <= self.entry_pct:
                    out[t] = -1.0
                else:
                    out[t] = 0.0
        self.positions = {t: s for t, s in out.items() if s != 0.0}
        return out


def ema_series(scores: pd.Series, half_life_weeks: float) -> pd.Series:
    """P4.1 R3.3 — EMA smoothing of a per-name score time series.
    scores: series indexed by rebalance dates for ONE ticker."""
    if half_life_weeks <= 0:
        return scores
    alpha = 1.0 - 0.5 ** (1.0 / half_life_weeks)
    return scores.ewm(alpha=alpha, adjust=False).mean()


def simulate_sw(preds: pd.DataFrame, weekly_ret: pd.DataFrame, groups: pd.Series,
                vol: pd.Series, beta: pd.Series, cfg: dict,
                rebalance_every: int = 1) -> tuple[pd.DataFrame, dict]:
    """P4.1 R3 — continuous-book simulation with hysteresis + EMA + partial adj.

    preds: (date,ticker,pred). weekly_ret: (date,ticker) -> fwd weekly return
    (labels_5d fwd_ret — Monday-open to Friday-close, the trading week after D).
    groups: (date,ticker) -> G group label. vol/beta: (date,ticker) -> raw
    trailing vol / market beta. rebalance_every: 1 = weekly, 4 = monthly (exp A).

    Positions are continuous; each rebalance trades lambda of the distance
    toward the target. Infeasible rebalances hold the existing book. Weights do
    not drift with returns between rebalances (research approximation,
    disclosed). Returns (weekly frame, diagnostics).
    """
    P = cfg["portfolio"]
    cap = P["name_cap"]
    gross = P["gross"]
    lam = P.get("lambda_adjust", 1.0)
    hl = P.get("ema_half_life_weeks", 0.0)
    ema_reset_gap_weeks = P.get("ema_reset_gap_weeks", 4)
    alpha = 1.0 - 0.5 ** (1.0 / hl) if hl and hl > 0 else 1.0
    rate = P["cost_bps_per_side"] / 1e4
    hyst = HysteresisState(P.get("entry_pct", 0.10), P.get("exit_pct", 0.35))

    lab = weekly_ret.set_index(["date", "ticker"])["fwd_ret"]
    positions: dict[str, float] = {}
    ema: dict[str, float] = {}
    last_seen: dict[str, pd.Timestamp] = {}
    weekly = []
    n_infeasible = 0
    iter_logs = []
    rebalance_manifest = []

    dates = sorted(preds["date"].unique())
    for i, d in enumerate(dates):
        g = preds[preds["date"] == d].set_index("ticker")["pred"]
        # EMA score smoothing (state carried per ticker across rebalances).
        # AM5: state resets to the fresh score when a ticker re-enters after an
        # absence longer than ema_reset_gap_weeks.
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

        if do_rebalance:
            sm = pd.Series({t: ema.get(t, np.nan) for t in g.index}).dropna()
            # ranks within the shared neutralization group G(.,D) — the same
            # within-group ordering the label measures and the neutrality
            # projection demeans (R1.5: one estimand in both stages)
            gm = pd.Series({t: groups.get((d, t), None) for t in sm.index})
            rdf = pd.DataFrame({"s": sm, "g": gm}).dropna()
            ranks = rdf.groupby("g")["s"].rank(pct=True) if len(rdf) else pd.Series(dtype=float)
            # AM5 cold start: strict entry bands only.  No exit-band seeding;
            # initial infeasibility is reported honestly in diagnostics.
            signs = hyst.update(ranks)
            elig = [t for t, sg in signs.items() if sg != 0.0 and t in sm.index]

            target = None
            manifest_row = {
                "date": d,
                "n_eligible": int(len(elig)),
                "n_names": 0,
                "infeasible": True,
                "infeasible_reason": None,
                "reason_code": "no_entries",
                "target_gross": float(gross),
                "achieved_gross": np.nan,
                "gross_ratio": np.nan,
                "solver": None,
                "solver_status": None,
            }
            if not elig:
                manifest_row["infeasible_reason"] = "no eligible entry-band names"
            else:
                sub = pd.DataFrame({
                    "s": sm.reindex(elig),
                    "g": [groups.get((d, t), None) for t in elig],
                    "v": [vol.get((d, t), np.nan) for t in elig],
                    "b": [beta.get((d, t), np.nan) for t in elig],
                }, index=elig).dropna()
                manifest_row["n_names"] = int(len(sub))
                if len(sub) < 10:
                    manifest_row["reason_code"] = "insufficient_names"
                    manifest_row["infeasible_reason"] = "fewer than 10 eligible names with complete inputs"
                else:
                    target, log = score_weights(
                        sub["s"], sub["g"], sub["v"], sub["b"], cap, gross,
                        max_iter=P.get("sw_cap_iterations", 25),
                        neut_tol=P.get("sw_neutrality_tol", 1e-6),
                        gross_tol=P.get("sw_gross_tol", 1e-9))
                    iter_logs.append({"date": d, **{k: v for k, v in log.items() if k != "violations"}})
                    manifest_row.update({
                        "n_names": int(log.get("n_names", len(sub))),
                        "infeasible": bool(log.get("infeasible", False)),
                        "infeasible_reason": log.get("infeasible_reason"),
                        "achieved_gross": float(log.get("achieved_gross", np.nan)),
                        "gross_ratio": float(log.get("gross_ratio", np.nan)),
                        "solver": log.get("exact_solver"),
                        "solver_status": log.get("exact_solver_status"),
                    })
                    if target is None:
                        manifest_row["infeasible"] = True
                        manifest_row["reason_code"] = "qp_infeasible"
                        if manifest_row["infeasible_reason"] is None:
                            manifest_row["infeasible_reason"] = "score-weighted construction returned no target"
                    else:
                        manifest_row["infeasible"] = False
                        manifest_row["infeasible_reason"] = None
                        manifest_row["reason_code"] = "ok"
            rebalance_manifest.append(manifest_row)
            if manifest_row["infeasible"]:
                n_infeasible += 1
            # partial adjustment toward target; infeasible/absent target = hold
            if target is not None:
                new_pos = dict(positions)
                allt = set(positions) | set(target.index)
                for t in allt:
                    tgt = float(target.get(t, 0.0))
                    cur = positions.get(t, 0.0)
                    # names outside target are exited fully at rate lambda
                    newp = cur + lam * (tgt - cur)
                    if abs(newp) < 1e-12:
                        new_pos.pop(t, None)
                    else:
                        new_pos[t] = newp
                turnover = sum(abs(new_pos.get(t, 0.0) - positions.get(t, 0.0)) for t in allt)
                positions = new_pos
            else:
                turnover = 0.0
        else:
            turnover = 0.0

        gross_ret = sum(w * lab.get((d, t), 0.0) for t, w in positions.items())
        cost = turnover * rate
        weekly.append({"date": d, "ret": gross_ret - cost, "ret_gross": gross_ret,
                       "cost": cost, "turnover": turnover,
                       "n_positions": len(positions)})

    wdf = pd.DataFrame(weekly)
    # AM12(a): gross is a risk cap, not a deployment target.  Disclose the
    # achieved-gross distribution across certified (reason_code=ok) rebalances;
    # no-entry/insufficient/QP-infeasible rows remain in the manifest but do
    # not enter the certified deployment distribution.
    ratios = pd.Series([r["gross_ratio"] for r in rebalance_manifest
                        if r.get("reason_code") == "ok"], dtype=float).dropna()
    gross_dist = {
        "n_certified": int(len(ratios)),
        "mean": float(ratios.mean()) if len(ratios) else np.nan,
        "min": float(ratios.min()) if len(ratios) else np.nan,
        "p10": float(ratios.quantile(0.10)) if len(ratios) else np.nan,
        "max": float(ratios.max()) if len(ratios) else np.nan,
    }
    diag = {"n_infeasible_rebalances": n_infeasible,
            "n_rebalances": int(np.ceil(len(dates) / rebalance_every)),
            "iter_logs_tail": iter_logs[-5:],
            "rebalance_manifest": rebalance_manifest,
            "achieved_gross_distribution": gross_dist,
            "gross_ratio_mean": gross_dist["mean"],
            "gross_ratio_min": gross_dist["min"],
            "gross_ratio_p10": gross_dist["p10"],
            "gross_ratio_max": gross_dist["max"]}
    return wdf, diag
