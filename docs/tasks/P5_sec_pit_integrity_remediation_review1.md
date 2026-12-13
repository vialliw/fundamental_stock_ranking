P5 v1 — Governing review
NEEDS_REVISION

Verdict: NEEDS_REVISION

The milestone has the right overall scope and a sensible task decomposition. It addresses the major defects identified in the audit, including the filings registry, duration-blind annual selection, incorrect period_end, destructive snapshot handling, duplicate ingestion, historical universe leakage and incomplete amendment provenance.

The execution order is also broadly correct: establish a protection floor before rewriting production fact and metric tables.

However, I would not approve v1 for implementation yet. There are several material gaps in the proposed fixes, particularly around historical membership reconstruction, amendment semantics, production migration safety and the distinction between deterministic results and genuinely correct PIT results.

The seven open decisions are answerable, but some require changes to the requirements themselves rather than simply choosing between the proposed options.

1. Critical review findings
C1 — T2 annual selection and T3 period-end repair need stronger matching rules

Severity: BLOCKING

R7–R10 are directionally correct, but the proposed selection rules are not yet sufficiently precise.

Issues:

A 300-day minimum is a useful filter, but it does not establish that a fact represents the correct annual reporting period. An unusual fiscal year, a 53-week year, a transition period or a comparative fact may still need special handling.

Allowing all instant facts into annual candidates is reasonable for balance-sheet metrics, but duration and instant facts must be treated as separate selection classes.

period-window is not defined. The implementation needs an explicit definition of how facts are grouped into the same reporting period.

The same-day fallback to accession number produces deterministic ordering, but does not necessarily identify the chronologically latest filing.

Required changes

Define annual-duration eligibility using both duration and fiscal-period alignment, not just a minimum number of days.

Keep instant metrics on a separate selection path.

Define the period-window grouping and its treatment of comparative facts.

Use acceptance_datetime when available. If unavailable, accession-number ordering may be used for deterministic selection, but the result must be labelled as an ordering fallback, not proven chronological precedence.

Preserve the complete winning-row provenance.

There is a further problem in R14:

The proposed repair join is:

(cik, accn, metric_name, fy)

That is not sufficiently selective. A single accession can contain multiple duration variants for the same metric and fiscal year — precisely the defect being corrected.

Change R14 to use a complete fact identity or an explicitly validated unique matching key, including the relevant period dates, unit and concept where available. Ambiguous matches must remain unrepaired and be reported.

C2 — T4 needs an explicit immutable-run and migration safety contract

Severity: BLOCKING

T4 is the most important operational protection in this milestone.

The current proposal has a sound direction, but it leaves important questions unanswered:

Does a run become visible before all its metrics and rankings have been written?

Can a failed run leave partially published results?

How are legacy rows distinguished from genuinely reproducible historical runs?

How is an interrupted migration resumed?

What happens if a deduplication operation fails after the staging table is built but before the original table is replaced?

Required changes

Introduce run lifecycle states, at minimum running, completed, and failed.

Publish a run as complete only after all required outputs and manifests have passed validation.

Ensure readers do not mistake incomplete runs for completed snapshots.

Add migration preconditions, postconditions and rollback/recovery procedures.

Record the database backup checksum and verify that the backup can actually be restored before destructive migration begins.

Use staging tables for large deduplication operations, with validation before swapping tables.

Ensure the migration can be safely restarted without deleting or corrupting previously preserved data.

The expected 7.56 million excess normalized rows make this especially important. A logically correct deduplication query is not enough to establish production safety.

Additional schema requirements

The runs table should include:

status

completed_at

supersedes_run_id or equivalent

error_summary for failed runs

The run manifest should also identify the code version and the precise configuration and data inputs used.

A legacy synthetic run_id must not imply that the old run is reproducible. Legacy rows should carry an explicit legacy/unverified status.

C3 — T6 does not yet establish a defensible strict-PIT universe

Severity: BLOCKING

R28–R31 are important, but the proposed backfill rule is insufficient.

The earliest fact filing date is not the same as the date a company entered the ranking universe.

For example, a company may have been publicly reporting financial data for years before being added to the project's selected universe. Using its earliest fact date would incorrectly make it eligible for historical rankings before it actually entered the research universe.

Likewise, today's configuration file cannot establish historical membership.

Required changes

Prefer historical universe configuration snapshots and Git history where available.

Use recorded membership-change events if they exist.

Use earliest filing date only as a clearly labelled proxy, never as proof of universe entry.

Add a membership confidence/status field, such as verified, reconstructed, or unknown.

Do not describe historical dates with unknown membership as strict-PIT results.

Define re-entry, removal and overlapping membership intervals explicitly.

There is also a temporal-data issue.

valid_from and valid_to alone are not always enough. You need to distinguish:

When a membership or metadata change was effective.

When the system learned or recorded that change.

That distinction matters when a historical change is discovered later.

R30 needs a stronger definition of pit_strict.

A strict-PIT result must use:

Facts available by the cutoff.

Universe membership valid and known by the cutoff.

Metadata available by the cutoff.

The applicable governance mapping and methodology version.

A reference distribution constructed without future information.

The future-observation invariance test is necessary, but it does not independently prove all five conditions.

C4 — T7 amendment scope classification cannot safely drive replacement semantics

Severity: BLOCKING

R32–R33 propose heuristic amendment linkage and classification using the fraction of original concepts re-reported.

I accept heuristic linkage as a practical solution, provided confidence and uncertainty are recorded.

I do not accept concept coverage as proof that an amendment is a full restatement.

A high fraction of repeated concepts does not necessarily mean that all previously reported facts should be replaced. A low fraction does not prove that the amendment is partial in every relevant sense.

Required changes

Treat amends_accession as a candidate relationship with confidence and supporting evidence.

Do not automatically infer that a linked amendment replaces the entire original filing.

Treat partial, full_restatement and unknown as descriptive classifications unless explicit replacement semantics have been independently established.

Define how a withdrawn or deleted fact is represented.

Define how an amendment that explicitly removes a previously reported value affects the selected result.

AC17 is currently too vague. It requires full-restatement rules and withdrawn-fact representation, but R32–R33 do not actually define them.

I would require a fact-level status model capable of distinguishing:

Reported.

Restated.

Withdrawn.

Superseded.

Unknown or unresolved.

Do not implement a blanket amendment replacement rule based solely on the heuristic classification.

C5 — T5 identity and T4 retention need a shared data-preservation policy

Severity: HIGH

R23–R27 correctly identify duplicate ingestion as a major problem. But the identity key remains unresolved, and the proposed first-write-wins rule needs more careful treatment.

My recommendation is to distinguish:

Fact identity: identifies the underlying reported fact.

Fact content: value and other attributes of that fact.

Source artifact identity: identifies the exact SEC payload from which it was ingested.

If value is included in the identity key, a changed value can be treated as a new fact rather than a conflicting version of the same reported fact. If it is excluded, first-write-wins can silently suppress a changed source payload.

The solution should not be to silently choose one behaviour.

Required changes

Define a canonical identity key excluding the reported value.

Store a content hash separately.

If the same identity arrives with different content, record a conflict and quarantine it for investigation.

Do not silently overwrite or silently discard conflicting facts.

Make the identity key consistent across raw and normalized ingestion, allowing for their different schemas.

Define null handling, decimal normalization, taxonomy/concept precedence and unit normalization.

Also, deduplication should preserve the original rows in a backup or migration evidence artifact until the migration has passed validation.

2. Rulings on the seven open decisions

#

	

Decision

	

Ruling




1

	

R16 rerun semantics

	

Choose multi-run coexistence.




2

	

R23 fact identity key

	

Exclude value from identity; retain content hash.




3

	

R28 membership backfill

	

Use historical membership evidence; earliest filing only as a labelled proxy.




4

	

R32 amendment linkage

	

Accept heuristic linkage with confidence and no automatic replacement.




5

	

R15 retention floor

	

Keep all required history by default; deletion must be explicit.




6

	

Raw artifact versioning

	

Use content-addressed, immutable artifact versions.




7

	

filings.files backfill depth

	

Backfill full available history.

Decision 1 — R16: rerun semantics
RULING: MULTI-RUN

Choose run_id coexistence as the primary model.

A rerun for the same analysis date and methodology must create a new run. It must not delete or silently replace the previous run.

The previous run can be marked superseded, but it must remain available.

I would retain an explicit --recompute flag as an operator acknowledgement, not as permission to delete an old run.

The important distinction:

A new computation creates a new run.

A previous run remains immutable.

A superseded run remains queryable and auditable.

A failed run remains recorded but is not published as a completed result.

This is more consistent with R17–R22 than refusing reruns by default.

Decision 2 — R23: fact identity key
RULING: VALUE EXCLUDED

Exclude value from the identity key.

Retain the value in the content hash.

If the same identity arrives with a different value, flag it as a content conflict rather than silently treating it as a normal duplicate.

The key should use the strongest available source identity:

CIK

Taxonomy

Concept

Unit

Accession number

Start date

End date

Instant date

Fiscal year and period

Form

Filing date

Frame, where applicable

Raw and normalized tables will have different physical keys, but their identity semantics must be documented and consistent.

Decision 3 — R28: membership backfill
RULING: RECONSTRUCT WITH CONFIDENCE

Do not use earliest fact filing as the default historical membership date.

Use, in order of preference:

Historical universe configuration snapshots.

Git history showing when a ticker entered or left the universe.

Recorded universe-change logs.

Earliest observed fact date only as a weak proxy.

Add a confidence/status field.

Historical results with unverified membership must be labelled reconstructed, not strict-PIT.

This is important because otherwise the system would replace one form of look-ahead with another.

Decision 4 — R32: amendment linkage
RULING: ACCEPT WITH LIMITS

Accept the proposed heuristic.

Same CIK, report date, base form and subsequent filing are reasonable candidate-matching criteria.

However:

Store confidence.

Store the matching rationale.

Preserve multiple candidates where ambiguous.

Do not automatically supersede the original accession.

Do not use the inferred link to decide whether all original facts should be deleted.

The relationship is evidence, not proof of full replacement.

Decision 5 — R15: retention policy
RULING: RETAIN BY DEFAULT

Keep all history needed to reproduce retained runs.

No automatic age-based deletion in the normal pipeline.

An explicit operator command may delete historical data only after:

Displaying the affected runs and dependent facts.

Recording the operator's confirmation.

Producing a deletion log.

Checking that the deletion does not break the reproducibility of retained runs.

I would not make a configurable retention window the default. It creates an easy route to accidentally deleting the evidence needed to audit historical results.

Decision 6 — raw artifact versioning
RULING: IMMUTABLE CONTENT-ADDRESSED VERSIONS

Use content-addressed, immutable versions for SEC submissions and companyfacts artifacts.

For example:

CIK

Endpoint

Retrieval timestamp

SEC filing/submission context

SHA-256 content hash

Storage key

Schema/parser version

A refresh must create a new artifact version rather than overwrite the previous artifact.

R2 object versioning may be an additional safeguard, but it should not be the only reproducibility mechanism.

A run should reference the exact artifact or fact-set manifest used to produce it.

Decision 7 — filings.files backfill depth
RULING: FULL AVAILABLE HISTORY

Choose full available history.

A bounded window would leave a known gap between the filing registry and the fact store, undermining the purpose of the repair.

The SEC auxiliary payloads provide historical filing metadata, so the backfill should consume all available auxiliary files.

Where an accession cannot be reconciled, document it as an exception rather than hiding the discrepancy.

If full backfill cannot be completed for operational reasons, the system must explicitly report incomplete coverage and must not claim full registry reconciliation.

3. Acceptance criteria and testability

The 22 ACs cover the issue well, but several require more precise pass/fail definitions.

AC

	

Review

	

Required clarification




AC1

	

Partial

	

Fixture-based parser test must be deterministic. AAPL live count should be a separate integration smoke test.




AC2

	

Pass with clarification

	

Define accession coverage denominator and explain expected unmatched accessions.




AC3

	

Pass

	

Test amendment-only refresh with an existing cache watermark.




AC4

	

Pass

	

Test fact-level /A counts with an empty or incomplete filings registry.




AC5

	

Pass with clarification

	

Include full-year, Q4 and instant-fact cases; verify quarterly and TTM outputs separately.




AC6

	

Partial

	

Distinguish deterministic fallback ordering from true chronological ordering.




AC7

	

Pass

	

Include ranking-input changes, not just metric-value changes.




AC8

	

Partial

	

Define the exact repair identity; the proposed join is insufficient.




AC9

	

Pass

	

Test all three output tables and verify row-level preservation.




AC10

	

Partial

	

Define explicit deletion controls and evidence, including fact deletion.




AC11

	

Partial

	

Include run lifecycle, legacy status and exact input manifests.




AC12

	

Pass

	

Test all component accessions and filing dates, not only a non-null provenance field.




AC13

	

Partial

	

Add conflicting-content ingestion tests, not just identical-payload retries.




AC14

	

Pass

	

Compare values and all provenance fields after shuffling.




AC15

	

Partial

	

Include uncertain historical membership and re-entry.




AC16

	

Partial

	

Test future changes to facts, universe, metadata and reference distribution independently.




AC17

	

Not ready

	

Define withdrawn facts and full-restatement behaviour before testing.




AC18

	

Pass with clarification

	

Verify confidence and ambiguity handling.




AC19

	

Partial

	

Test historical SIC and metadata changes using both effective time and knowledge time.




AC20

	

Pass

	

Test cache replacement and loss of local cache files.




AC21

	

Partial

	

Define the exact test chunking and execution-count reconciliation.




AC22

	

Pass

	

Evidence pack must include unresolved exceptions and limitations.

Additional test requirements

I would add the following tests to the gate.

A. Migration recovery

Backup and restore validation.

Migration interrupted during staging.

Migration interrupted before table swap.

Migration rerun after successful completion.

Original and migrated row counts reconciled.

No data loss from a failed migration.

B. Run integrity

Failed run does not appear as completed.

Two concurrent attempts for the same analysis date do not corrupt each other.

Superseding a run does not change its stored outputs.

Legacy rows are not misrepresented as fully reproducible runs.

C. Fact conflict handling

Identical fact identity and content produces zero additional rows.

Identical identity but changed content produces a conflict record.

Conflicting content does not silently alter historical rankings.

D. PIT invariance

Adding a future filing does not change a historical metric.

Adding a future company does not change a historical PIT universe.

Changing current SIC does not change a historical PIT result.

Changing a current governance map does not change a historical PIT result.

Adding future observations does not change the historical strict-PIT reference distribution.

E. Amendment semantics

Partial amendment leaves unaffected facts and their provenance unchanged.

Full restatement follows explicit, tested rules.

Withdrawn facts are represented distinctly from facts that were never reported.

An ambiguous amendment link does not cause destructive replacement.

4. Task-order and scope assessment

The proposed execution order is broadly sound:

T1 → T4a → T2 → T3 → T5 → T4b → T6 → T7 → GATE

I approve the principle that T4a must precede production rewrites.

I would add two controls:

T1 must remain strictly additive. Do not allow its backfill to rewrite existing fact or metric records. Because the existing filings table uses INSERT OR REPLACE, the implementation must also preserve the original registry state and record changes.

T4a must include an operational freeze. No concurrent pipeline, ranking or housekeeping operation may mutate the production database during the migration window.

One further issue: R15 must protect facts as well as derived snapshots. A retained ranking cannot be fully reproduced if the fact history needed to calculate it has been deleted.

The non-changes section is acceptable, but the methodology_version remaining unchanged must not be interpreted as meaning that the new PIT score is equivalent to the old score. score_type must distinguish the two.

5. Completeness against GitHub issue #1

The seven-task decomposition covers the thirteen original issue sections.

However, I would not yet call it complete against the issue's acceptance criteria because:

Raw artifact versioning is still unresolved.

Strict-PIT universe reconstruction is not sufficiently qualified.

Withdrawn-fact semantics are not defined.

The production migration and recovery contract is incomplete.

Some repair operations use ambiguous matching keys.

The definition of strict-PIT reference semantics needs to be explicit.

These are not reasons to expand the milestone beyond its stated scope. They are reasons to make the existing requirements implementable and verifiable.

6. Required v2 changes

Before implementation, revise the specification to include these changes:

Priority

	

Required v2 change




P0

	

Strengthen annual selection and period-window definitions.




P0

	

Replace the ambiguous R14 repair join with a validated fact identity.




P0

	

Add migration staging, backup-restore validation, recovery and concurrency controls.




P0

	

Define run lifecycle and immutable publication semantics.




P0

	

Define strict-PIT membership confidence and unknown-history treatment.




P0

	

Define withdrawn-fact and full-restatement semantics.




P1

	

Finalize fact identity and conflicting-content handling.




P1

	

Finalize immutable raw artifact versioning.




P1

	

Define the historical reference distribution for pit_strict.




P1

	

Tighten the affected ACs and add the missing tests above.

Implementation restriction: No production fact-table rewrite, deduplication, metric repair or historical snapshot deletion should begin under v1. T1 may proceed only if it remains additive and has its own verified backup and rollback procedure. The full milestone should wait for v2 approval.

Final verdict

The architecture is directionally sound, and the seven-task structure is appropriate. The major concern is not the scope; it is whether the proposed implementation can make defensible claims about historical correctness after changing the production database.

In particular, deterministic ordering is not necessarily chronological correctness, inferred membership is not verified PIT membership, and inferred amendment scope is not proof of replacement semantics.

Those distinctions must be encoded in the specification and the stored data, not left to implementation notes.

STATUS: NEEDS_REVISION
