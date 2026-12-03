# P42-T8 Challenger final delta review

**Verdict: APPROVED** — no HIGH/MEDIUM blocking findings. 3 non-blocking LOW editorial items.

Independently verified: MDE arithmetic exact (SE 0.001984, MDE 0.005559); noisy-static MC
(mean +0.00006, range [-0.0037,+0.0040], observed inside); timing benchmark power 0.9828
verified by independent z computation; Spearman-Pearson inversion direction correct
(0.918073 -> 0.924804, achieved match error -0.0006); plus-one MC resolution correct;
verdict symmetrically non-identifying — no overclaim in either direction.

Key power-curve context documented: at observed precision, true innovation IC 0.002 → power
0.17; 0.004 → 0.52; 0.0081 → 0.98. Economically-small fast timing is undetectable AND
economically irrelevant at retail cost structures — the unresolved region and the irrelevant
region coincide.

LOW (non-blocking, disclosure-level): (1) 10% timing benchmark is single-point — a power
curve table would be harder to misread; (2) noisy-static MC innovation dispersion 0.0342 vs
observed 0.0404 — nuisance mismatch worth disclosing; (3) "mechanical slow-feature
persistence" editorially categorical — "consistent with" preferred.

## P4.2 cycle closed
Review rounds: T2 (3H/4M/1L statistical invalidity) → T4 (2H/3M inference circularity) →
T6 (1H/3M/1L calibration) → T8 APPROVED. Final verdict in decomp42_report.md is the certified
scientific statement of the P4.2 phase.
