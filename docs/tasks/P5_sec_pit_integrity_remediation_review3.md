The five review-2 blockers are resolved in v3. The changes to T1 insert-only behaviour, T3 repair ordering, annual selection, run lifecycle and PIT reference construction address the previous findings. The cleanups are also reflected in the relevant requirements and acceptance criteria.

I have three remaining issues. They are narrower than the v2 blockers, but should be resolved before implementation because they affect the strength of the pit_strict and reproducibility claims.

C1 — R11: Define the authoritative FY-end population and tie handling

Severity: Medium

R11 defines the authoritative FY-end as the modal end_date among an issuer's fp="FY" annual-duration facts. However, it does not define the eligible fact population used to calculate that mode.

Facts from different concepts, dimensions, contexts or accessions could contribute different end dates. A tie between modal dates is also not explicitly resolved.

Required cleanup:

Define which facts contribute to the modal calculation, including treatment of dimensional facts and duplicate contexts.

Define deterministic handling of tied modal dates.

Specify what happens when the modal date conflicts with the annual filing's report_date. Logging the disagreement is useful, but the selection rule should be explicit.

Preserve the evidence used to establish the authoritative end date.

If these conditions cannot establish one reliable FY-end, classify the group as ambiguous_period rather than selecting a winner.

C2 — R26 / AC22: Reproducibility test must compare rebuilt outputs

Severity: High

R26 now defines a fact-set digest and requires reconstruction from manifest inputs. This addresses the earlier problem of treating hashes alone as proof of reproducibility.

However, the acceptance criterion still does not explicitly require the rebuilt ranking outputs to match the original completed run. Rebuilding the same fact-set digest does not prove that the complete ranking calculation is reproducible.

Required cleanup:

AC22 should require an independent rebuild using the recorded run inputs and comparison of at least:

Selected fact identities and content hashes.

Universe membership and score type.

Reference distribution and applicable configuration/mapping versions.

Per-ticker factor values, composite scores and final ranks.

Relevant provenance fields.

Define exact equality requirements for deterministic fields and explicit tolerances for any permitted floating-point differences. A mismatch must fail the test, not merely produce a warning.

Also ensure the manifest identifies the immutable or recoverable versions of every material input. A hash without access to the corresponding input is not sufficient for reconstruction.

C3 — R39 / R40 / AC16: Strict-PIT methodology and configuration validity

Severity: Medium

R39 requires an applicable methodology version, while R22 records config_hash. However, pit_strict does not explicitly require the scoring configuration itself to have been effective and knowable at historical date T.

The explicit non-change to ranking.yaml reduces the immediate risk, but it does not establish a general PIT guarantee if configuration or methodology changes in a later milestone.

Required cleanup:

Define the effective-time and knowledge-time requirements for methodology and scoring configuration.

Require the applicable configuration to be recoverable from the recorded version or immutable artifact.

Extend AC16 with a future configuration/methodology change test: adding a configuration version that became available after T must not alter the historical pit_strict result.

If the project deliberately treats methodology as fixed for the entire historical period, state that as an explicit limitation rather than implying that methodology is historically PIT.

Review decision

Review area

	

Result




v2 findings C1–C5

	

Resolved




D1–D7 decisions

	

Preserved




T1 additive registry repair

	

Satisfactory




T2 annual selection

	

Substantially improved; C1 remains




T3 repair identity and ordering

	

Satisfactory




T4 lifecycle and migration safety

	

Satisfactory




T5 deduplication and conflict handling

	

Satisfactory




T6 PIT universe and score separation

	

C3 remains




T7 provenance and amendment semantics

	

Satisfactory




Reproducibility verification

	

C2 remains

STATUS: APPROVE WITH REQUIRED CLEANUPS
