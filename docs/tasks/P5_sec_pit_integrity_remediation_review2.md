P5 v2 — Review 2
NEEDS REVISION

The revision addresses the five major concerns from v1 substantially. The improvements to run lifecycle, migration safety, bitemporal membership, amendment semantics and fact-conflict handling are directionally correct.

However, v2 still contains several implementation-level ambiguities and contradictions that could produce incorrect annual metrics, mutate supposedly protected data, or mislabel historical results as strictly PIT. I would not authorize production implementation under this version yet.

Blocking concerns
C1 — T1 is not strictly additive

Severity: BLOCKING

R7 describes T1 as strictly additive, but explicitly permits INSERT OR REPLACE after recording existing rows in a migration log.

Recording the old values does not make a replacement additive. It still allows existing filing-registry records to be overwritten during the supposedly safe first task.

This is especially important because the registry is the source for same-day acceptance-time ordering and amendment relationships.

Required revision:

Use insert-if-absent semantics for existing (cik, accession_number) records.

If an existing accession conflicts with the incoming record, preserve the existing row and write the discrepancy to a conflict/audit table.

Do not overwrite existing records during T1.

If reconciliation requires an update, make it a separate, explicitly approved migration after T4a.

R8's independent backup and rollback requirement should remain.

C2 — T3 repair precedes deduplication, but its identity test will reject many valid matches

Severity: BLOCKING

The contractual order is:

T1 → T4a → T2 → T3 → T5 → T4b → T6 → T7

However, R16 requires exactly one matching row in normalized_facts before repairing a stored metric.

R0 reports approximately 7.56 million excess normalized-fact rows. Exact duplicates can therefore make a perfectly identifiable fact appear to have multiple matches.

The consequence is that T3 may skip a large number of repairable rows before T5 removes the duplicates.

There is also a smaller identity inconsistency: R16 calls its key complete, but it does not match the canonical identity specified in R31. R31 includes form, filed and frame, among other fields.

Required revision:

Either:

Move T5 deduplication before T3 repair, while preserving the protection floor; or

Make R16 resolve against distinct canonical fact identities, collapsing exact duplicate copies for matching purposes while rejecting genuinely conflicting matches.

Use one canonical fact-identity definition across ingestion, deduplication and repair. Do not maintain two subtly different definitions of a complete identity.

C3 — Annual selection still does not define one authoritative annual window

Severity: BLOCKING

R9–R13 are substantially stronger than v1, but two ambiguities remain.

First: R10's alignment condition.

The condition accepts a duration fact when either:

Its end date matches the modal fiscal period end; or

Its fp is FY.

That second condition can bypass the end-date alignment test. The spec does not explain how to handle conflicting FY facts with different end dates.

Second: R11's grouping.

Grouping by (end_date, duration_class) can produce multiple annual windows for the same (cik, ticker, metric_name, fy). The spec does not define which window becomes the canonical annual output if multiple eligible windows survive.

It also does not explain how two annual-duration facts with the same end date but different start dates are distinguished.

Required revision:

Define a deterministic annual-period resolution procedure:

Determine the authoritative fiscal period end for the issuer and fiscal year.

Identify the eligible annual duration window, including its start and end dates.

Select the latest-filed fact within that window.

Keep other windows available for comparative or diagnostic purposes, but do not let them compete for the canonical FY metric.

Define what happens when the authoritative window cannot be established: reject, flag, or explicitly classify as ambiguous.

The ADTN regression must remain, but it is not sufficient by itself to validate the full selection rule.

C4 — Run lifecycle definition is internally inconsistent

Severity: BLOCKING

R22 defines:

status ∈ {running, completed, failed, superseded}

But R24 requires legacy rows to receive:

status='legacy_unverified'

That status is not in the permitted set.

This is not merely a documentation issue: it affects the schema constraint, migration and query behaviour.

There is also a lifecycle question that needs to be explicit. When a new run supersedes an existing completed run, the old run's status changes. The new run must not cause the old run's outputs to be modified or become inaccessible.

Required revision:

Add legacy_unverified to the permitted lifecycle states.

Define allowed state transitions, including when a run becomes superseded.

Supersede the previous run only when the replacement run has passed publication validation.

Make the superseding operation atomic.

Preserve the old run's outputs and manifests.

Ensure default readers select only the intended published run, while allowing explicit retrieval of superseded and legacy runs.

The multi-run approach itself is accepted.

C5 — Strict-PIT scoring and reproducibility still need a more precise contract

Severity: BLOCKING

R39 defines five conditions for pit_strict, which is a good improvement. However, condition (v) says the reference distribution must be constructed without future information without defining how that distribution is constructed.

That leaves a material implementation choice unresolved.

For example, a historical cross-sectional reference could use:

Only companies eligible at date T, with their information available at T;

A rolling historical reference window ending at T; or

A fixed reference distribution established before T.

These approaches can produce different rankings, even if none uses future observations.

There are two additional gaps:

R46 records a governance mapping hash, but does not establish that the mapping itself was available at the historical cutoff. A current mapping hash applied retrospectively is reproducible, but not necessarily PIT.

R26 stores a fact-set digest, but the spec should define exactly how the digest is constructed and how it identifies the facts used by a run. A hash alone is not a recoverable input manifest.

Required revision:

Define the strict-PIT reference construction method, including its eligible universe, observation window and availability cutoff.

Require effective-time and knowledge-time validity for governance mappings, or label historical outputs as reconstructed where that evidence is unavailable.

Define the canonical fact-manifest contents and digest procedure, including the selected fact identities and relevant parser/mapping versions.

Add a reproducibility test that reconstructs a completed run from its recorded inputs, rather than only checking that two stored runs have matching hashes.

The distinction between pit_strict and comparability must remain.

Required cleanups

These are not separate reasons for the verdict, but should be addressed in the next revision.

Area

	

Required clarification




AC count

	

Changelog claims 24 ACs, but the displayed specification contains AC1–AC22. Correct the count or include the missing criteria.




R36 membership

	

Define deterministic precedence when overlapping membership intervals have different confidence levels.




R14 / R47 derived metrics

	

Define period_end for non-TTM derived ratios: it should reflect the common reporting period of their material inputs, not an arbitrarily selected source fact.




R41 / R44 fact status

	

Specify the evidence required to assign withdrawn, and record the evidence and reason. Do not infer withdrawal merely from an amendment's apparent scope.




R49 raw artifacts

	

Define write-once enforcement and test that an existing content-addressed artifact cannot be silently overwritten.




AC17

	

Distinguish full restatement from partial amendment in terms of fact selection and status transitions. Scope classification is descriptive only, so the actual selection rules must be independently testable.




R48 shares

	

Reconcile sec_shares_facts coverage against existing normalized shares before switching the canonical source. Do not assume the immutable store contains every historical fact.




R18 deletion

	

Until run manifests and dependency records exist, prohibit intentional deletion of facts needed by legacy historical outputs. The reproducibility check cannot yet be fully relied upon.

Seven decision rulings

The seven decisions from v1 remain accepted, subject to the implementation safeguards below.

Decision

	

Ruling

	

Qualification




D1 — Multi-run

	

ACCEPT

	

Preserve superseded outputs; correct lifecycle state inconsistency in C4.




D2 — Value excluded from identity

	

ACCEPT

	

Conflict quarantine is essential; distinguish exact duplicates from changed-content conflicts.




D3 — Reconstructed membership

	

ACCEPT

	

Confidence labels and reconstructed-not-PIT labelling must be enforced.




D4 — Heuristic amendment links

	

ACCEPT WITH LIMITS

	

Links remain evidence, not proof of replacement.




D5 — Retain by default

	

ACCEPT

	

No automatic age-based deletion of facts or derived outputs.




D6 — Immutable raw artifacts

	

ACCEPT

	

Content-addressed storage must be enforced as write-once.




D7 — Full available history

	

ACCEPT

	

Full SEC-available history, with incomplete coverage explicitly reported.

Overall assessment

The v2 architecture is materially improved. In particular:

The migration safety contract is much stronger.

The distinction between verified and reconstructed historical membership is appropriate.

Amendment scope is no longer allowed to drive destructive replacement.

Fact conflicts are preserved for investigation rather than silently resolved.

Multi-run versioning is a better foundation for reproducibility than overwriting historical outputs.

The remaining blockers are concentrated in the interfaces between tasks: additive registry repair, deduplication versus metric repair ordering, annual-window resolution, run lifecycle consistency and the actual definition of strict-PIT scoring.

These are correctness and data-integrity requirements, not cosmetic refinements. They should be settled before Devin starts production implementation.

Next revision: address C1–C5 explicitly, retain the seven decision rulings, and include a short dependency table showing which task establishes the prerequisites for each subsequent migration.

STATUS: NEEDS_REVISION
