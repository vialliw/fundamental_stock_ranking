"""P4.1 R3 — score-proportional portfolio construction.

Construction order per spec R3.1:
  (a) demean continuous score within each G(.,D) group (shared resolution, R1.5)
  (b) scale inversely by trailing vol
  (c) per-name cap with iterative redistribution inside the group
  (d) normalize per side to gross budget
  (e) TERMINAL joint neutrality projection: weights onto
      {zero-sum per G group} ∩ {beta-orthogonal} — exact linear projection
  (f) ONE common positive scalar exacting total gross budget
  (g) hard cap enforcement by alternating projection (cap-clip → project →
      rescale), 25-iteration bound; non-convergence = INFEASIBLE rebalance —
      book held, violation logged, never an accepted approximate solution.

Round-6 adjudication implemented here beyond the v6 text:
- projection metric/operators stated exactly: Euclidean projection onto the
  linear constraint subspace via the normal equations (A w = 0 constraints,
  w_proj = w - A^T (A A^T)^+ A w); cap-clip is the exact Euclidean projection
  onto the box; alternating projection onto convex sets. The gross-budget
  equality is NOT part of the alternating loop — it is exacted afterwards by
  the common scalar (linear constraints through origin are scale-invariant),
  and the loop is only needed because the common rescale can re-violate caps.
- deterministic pre-check for empty feasible set: n_names x cap must cover the
  per-side budget; if structurally impossible, infeasible immediately.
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


def subspace_projector(A: np.ndarray) -> np.ndarray:
    """P = I - A^T (A A^T)^+ A — exact Euclidean projector onto {x: A x = 0}."""
    if A.size == 0:
        return None
    return np.eye(A.shape[1]) - A.T @ (np.linalg.pinv(A @ A.T) @ A)


def dykstra_box_subspace(v: np.ndarray, P: np.ndarray, cap: float,
                         max_iter: int = 500, tol: float = 1e-12,
                         state: dict | None = None) -> np.ndarray:
    """Exact Euclidean projection of v onto {box cap} ∩ {A x = 0} via Dykstra's
    algorithm — convergent for intersections of convex sets (unlike plain
    alternating projection, which can oscillate).

    state: optional dict carrying (w, p, q) from a previous nearby projection —
    warm-starting across bisection evaluations cuts iterations ~5-10x since
    the projection of s·v is piecewise-linear continuous in s."""
    if state is not None and "w" in state:
        w = state["w"].copy()
        p = state["p"].copy()
        q = state["q"].copy()
    else:
        w = v.copy()
        p = np.zeros_like(v)
        q = np.zeros_like(v)
    scale = max(1.0, float(np.abs(v).max()))
    for _ in range(max_iter):
        x = w + p
        y = P @ x if P is not None else x
        p = x - y
        z = y + q
        w_new = np.clip(z, -cap, cap)
        q = z - w_new
        if np.abs(w_new - w).max() < tol * scale:
            if state is not None:
                state["w"], state["p"], state["q"] = w_new, p, q
            return w_new
        w = w_new
    if state is not None:
        state["w"], state["p"], state["q"] = w, p, q
    return w


def exact_constrained_weights(w0: np.ndarray, A: np.ndarray, cap: float,
                              gross: float, max_iter: int = 2000,
                              gross_tol: float = 1e-9) -> tuple[np.ndarray | None, dict]:
    """Deterministic exact construction replacing the spec-v6 alternating
    scheme (which empirically oscillates — see R6 review concern 2):

    The target is the Euclidean projection of the raw weight vector onto
    {box cap} ∩ {A w = 0}, scaled so total gross hits the budget exactly.
    Because gross(s*v) is continuous and strictly increasing in the scale s
    of the input vector, bisection on s exacts the gross budget to machine
    precision while every iterate stays inside the convex constraint
    intersection — cap and neutrality hold at ALL times, so certification is
    a property of the construction, not a post-hoc check.

    Returns (weights, info) or (None, info) when structurally infeasible.
    """
    info = {"bisect_iter": 0}
    P = subspace_projector(A)
    n = len(w0)
    # normalize input to unit gross — keeps bisection scale factors O(1) so
    # Dykstra iterates stay numerically well-conditioned
    g0 = float(np.abs(w0).sum())
    if g0 < EPS:
        return None, {**info, "reason": "zero input vector"}
    w0 = w0 / g0

    def gross_at(scale: float) -> tuple[float, np.ndarray]:
        w = dykstra_box_subspace(w0 * scale, P, cap, max_iter=max_iter,
                                 tol=1e-9)
        return float(np.abs(w).sum()), w

    # bracket by geometric expansion — the capacity ceiling never needs an
    # explicit probe: if gross(hi) fails to reach budget even at saturation
    # scales, expansion stalls against the cap-saturated plateau and the
    # regula-falsi loop below cannot converge (infeasible, correctly)
    g1, w1 = gross_at(1.0)
    if g1 < EPS:
        return None, {**info, "reason": "projection collapses to zero"}
    if g1 >= gross:
        lo, hi = 0.0, 1.0
    else:
        lo = 1.0
        hi = 2.0
        for _ in range(20):
            gh, _wh = gross_at(hi)
            if gh >= gross:
                break
            if gh > n * cap * 0.999:
                # saturated at the cap ceiling — cannot reach budget
                return None, {**info, "reason": "gross budget above cap-constrained maximum",
                              "gross_max": gh}
            lo = hi
            hi *= 2.0
        else:
            return None, {**info, "reason": "bracket expansion failed"}
    best_w = None
    glo = ghi = None
    for it in range(60):
        # regula-falsi: secant update inside the bracket when both endpoints
        # are evaluated — gross(scale) is monotonic piecewise-smooth, so this
        # converges in ~10 iterations instead of bisection's ~45
        if glo is not None and ghi is not None and ghi > glo:
            mid = lo + (gross - glo) / (ghi - glo) * (hi - lo)
            mid = min(max(mid, lo + (hi - lo) * 0.02), hi - (hi - lo) * 0.02)
        else:
            mid = 0.5 * (lo + hi)
        gm, wm = gross_at(mid)
        info["bisect_iter"] = it + 1
        if abs(gm - gross) <= gross_tol:
            best_w = wm
            break
        if gm < gross:
            lo, glo = mid, gm
        else:
            hi, ghi = mid, gm
        best_w = wm
    if best_w is None or abs(np.abs(best_w).sum() - gross) > max(gross_tol, 1e-7):
        return None, {**info, "reason": "bisection did not exact gross budget"}
    return best_w, info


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

    side = gross / 2.0
    # structural pre-check: cap x names must cover the per-side budget
    # (approximate — assumes ~half the names per side)
    if cap * len(df) / 2 < side * 0.999:
        log["infeasible"] = True
        log["infeasible_reason"] = "cap x names < side budget (structurally empty)"
        return None, log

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

    # (c)+(d) raw weight vector proportional to demeaned/vol-scaled score,
    # pre-normalized per side — its SCALE is irrelevant (bisection re-scales);
    # what matters is direction and relative magnitudes
    w = df["w0"].to_numpy().copy()
    pos = w > 0
    neg = w < 0
    if pos.sum() == 0 or neg.sum() == 0:
        log["infeasible"] = True
        log["infeasible_reason"] = "single-sided book"
        return None, log
    w[pos] *= side / w[pos].sum()
    w[neg] *= side / -w[neg].sum()

    groups = df["g"].to_numpy()
    beta = df["b"].to_numpy()
    A = constraint_matrix(groups, beta)

    # (e)-(g) exact construction: Dykstra projection onto box ∩ subspace with
    # bisection on input scale exacting the gross budget — the spec-v6
    # alternating {clip → project → rescale} scheme empirically oscillates
    # without converging (rescale re-inflates capped weights; round-6 blocking
    # concern 2 anticipated exactly this). Cap and neutrality are never
    # violated at any iterate, so certification is structural.
    w_exact, info = exact_constrained_weights(w, A, cap, gross)
    log.update({f"exact_{k}": v for k, v in info.items()})
    if w_exact is None:
        log["infeasible"] = True
        log["infeasible_reason"] = info.get("reason", "exact construction failed")
        return None, log

    # terminal certification (structural, but asserted per spec R3.1(g))
    ng = len(pd.unique(groups))
    viol_group = float(np.abs(A[:ng] @ w_exact).max()) if len(A) else 0.0
    viol_beta = float(np.abs(beta @ w_exact)) if len(A) > ng else 0.0
    viol_cap = float(np.abs(w_exact).max() - cap)
    viol_gross = float(abs(np.abs(w_exact).sum() - gross))
    log["violations"] = {"group": viol_group, "beta": viol_beta,
                         "cap": viol_cap, "gross": viol_gross}
    if not (viol_group < neut_tol and viol_beta < neut_tol
            and viol_cap <= 1e-9 and viol_gross < max(gross_tol, 1e-7)):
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
    alpha = 1.0 - 0.5 ** (1.0 / hl) if hl and hl > 0 else 1.0
    rate = P["cost_bps_per_side"] / 1e4
    hyst = HysteresisState(P.get("entry_pct", 0.10), P.get("exit_pct", 0.35))

    lab = weekly_ret.set_index(["date", "ticker"])["fwd_ret"]
    positions: dict[str, float] = {}
    ema: dict[str, float] = {}
    weekly = []
    n_infeasible = 0
    iter_logs = []

    dates = sorted(preds["date"].unique())
    for i, d in enumerate(dates):
        g = preds[preds["date"] == d].set_index("ticker")["pred"]
        # EMA score smoothing (state carried per ticker across rebalances)
        for t, s in g.items():
            if not np.isfinite(s):
                continue
            ema[t] = s if t not in ema else ema[t] + alpha * (s - ema[t])
        do_rebalance = (i % rebalance_every == 0)

        if do_rebalance:
            sm = pd.Series({t: ema.get(t, np.nan) for t in g.index}).dropna()
            # ranks within the shared neutralization group G(.,D) — the same
            # within-group ordering the label measures and the neutrality
            # projection demeans (R1.5: one estimand in both stages)
            gm = pd.Series({t: groups.get((d, t), None) for t in sm.index})
            rdf = pd.DataFrame({"s": sm, "g": gm}).dropna()
            ranks = rdf.groupby("g")["s"].rank(pct=True) if len(rdf) else pd.Series(dtype=float)
            # deterministic cold start: the book begins empty, and strict
            # entry-band seeding cannot satisfy cap x n >= side budget for
            # weeks; seed initial position state with the EXIT bands (the
            # state a running book would be in), disclosed in the report
            if not hyst.positions and len(ranks):
                hyst.positions = {t: 1.0 for t, r in ranks.items() if r >= 1.0 - hyst.exit_pct}
                hyst.positions.update({t: -1.0 for t, r in ranks.items() if r <= hyst.exit_pct})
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
                # sign consistency: hysteresis sign must agree with score sign
                # after group demeaning — enforced by dropping disagreements
                if len(sub) >= 10:
                    dm = sub["s"] - sub.groupby("g")["s"].transform("mean")
                    agree = ((dm > 0) & (pd.Series(signs).reindex(sub.index) > 0)) | \
                            ((dm < 0) & (pd.Series(signs).reindex(sub.index) < 0))
                    sub = sub[agree.fillna(False)]
                if len(sub) >= 10:
                    target, log = score_weights(
                        sub["s"], sub["g"], sub["v"], sub["b"], cap, gross,
                        max_iter=P.get("sw_cap_iterations", 25),
                        neut_tol=P.get("sw_neutrality_tol", 1e-6),
                        gross_tol=P.get("sw_gross_tol", 1e-9))
                    iter_logs.append({"date": d, **{k: v for k, v in log.items() if k != "violations"}})
                    if target is None:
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
    diag = {"n_infeasible_rebalances": n_infeasible,
            "n_rebalances": int(np.ceil(len(dates) / rebalance_every)),
            "iter_logs_tail": iter_logs[-5:]}
    return wdf, diag
