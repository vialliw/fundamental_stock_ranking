Recommendation

Proceed with A + B as the next governed milestone pair, and allow a narrowly scoped subset of C in parallel. Do not use D as a shortcut to OD4.

The current dormant ruling is doing what it was designed to do: preventing a coverage/mapping problem from being disguised as valuation signal. The measured state—29.5% score coverage, 51.6% NULL/Unknown peer group, and 10/12 qualifying sectors below the sector coverage floor—points directly to classification coverage rather than composite mechanics. 
P3_5_R0_evidence(1)

Ranked paths
Rank	Direction	OD4 impact	Product usefulness	Governance
1	A. Peer-group mapping remediation	Very high	High	New upstream-data milestone; no P3.5 methodology change if mapping semantics themselves are not changed
2	B. Formal OD4 telemetry	Medium indirectly	High	Plain governed implementation
3	C. Orthogonal valuation improvements	Low	High	Usually plain implementation if persisted valuation semantics stay unchanged
4	E. Mapping diagnostics / remediation queue	High indirectly	Medium-high	Plain upstream-data tooling; ideally part of A
5	D. Alternative benchmark/fallback dimensions	Potentially high	Potentially high	Methodology review required before affecting valuation_score
—	Do nothing	None	None	Safe, but unnecessarily passive
1. A — Peer-group mapping remediation: best next milestone

This is the cleanest way forward because it attacks the actual measured failure mode rather than modifying the gate.

The live R0 evidence shows NO_GROUP is not a marginal problem: 581/1,125 evaluated rows are NULL/Unknown peer group, and the Unknown sector bucket itself has only 5/102 scored names. 
P3_5_R0_evidence(1)

I would make this a separate milestone—something like P3.6 Classification Coverage Remediation—rather than reopening P3.3 or P3.5.

What the spec should pin

1. Canonical sources of truth

First establish exactly how:

sector
industry
peer_group

are presently assigned.

The R0 should trace the complete chain from raw issuer/security identity through any issuer_classes, governance/adjudication tables, mapping files/config, and finally ranking_results.

The spec should explicitly distinguish:

externally sourced classification,
deterministic derived mapping,
manually governed override,
unresolved/Unknown.

Do not permit an opaque “fill missing peer groups” spreadsheet.

2. Mapping governance

Each added or changed mapping should have at minimum:

stable issuer identifier, not just ticker where possible;
resulting sector / industry / peer group;
source/evidence;
mapping rule or rationale;
effective-from date;
optional effective-to date;
provenance/version;
reviewer/adjudication state where manual judgment is involved.

The governing principle should be: classification remediation improves information; it must not be optimized to make valuation coverage or OD4 pass.

In particular, prohibit:

assigning a broad peer group merely because it has enough observations;
moving issuers between groups to improve valuation percentiles;
calibrating mappings against resulting valuation scores or VALUE_TRAP matches.

That would turn upstream curation into hidden methodology tuning.

3. Deterministic peer-group taxonomy

The peer-group vocabulary itself should be frozen or versioned.

The remediation milestone should answer:

What peer groups are legal?
What industry→peer-group relationships are allowed?
Can one industry map to several peer groups?
What issuer characteristics determine that split?
What happens when classification evidence conflicts?

Avoid unconstrained free-text categories.

4. Coverage diagnostics before edits

Produce a pre-remediation table such as:

sector → industry → peer_group → evaluated_n → unknown_n → valuation_score_coverage

Then rank missing mappings by impact.

This gives a remediation queue without using valuation outcomes themselves to determine the classification.

For example, prioritizing an unmapped industry with 80 issuers is legitimate. Prioritizing issuers because mapping them would make OD4 hit 70% is not.

5. Post-remediation evidence

Report:

peer_group known rate before/after;
valuation-score coverage before/after;
sector-level coverage before/after;
count of mapping additions/changes;
unresolved Unknown population;
OD4 measurement using the unchanged R7 query.

The milestone can improve OD4, but OD4 remains an independent measurement, not the acceptance criterion for the mapping project.

2. PIT treatment is the most important issue in A

This needs explicit review.

A classification map added today must not automatically imply:

“We knew this peer group on every historical date.”

There are two defensible models.

Preferred: effective-dated classification

Persist classifications with effective dates/provenance and reconstruct the classification that was valid/knowable as of each historical snapshot.

That is strongest for future P3.0 historical reconstruction because P3.0 valuation must be PIT-correct at each anchor. The P3.5 R0 already found that historical reconstruction needs a genuine PIT valuation path, not merely today's valuation merged onto old dates. 
P3_5_R0_evidence(1)

Acceptable only if explicitly governed: taxonomy backfill

Some mappings may represent a timeless identity correction rather than newly learned economic information—for example, fixing a deterministic mapping omission from an already-known historical industry.

Those could potentially be applied retrospectively, but only if the spec explicitly distinguishes:

data correction/backfill, versus
new classification information.

Do not silently overwrite historical classifications.

This distinction matters because otherwise improved mapping today could retroactively change old relative percentiles, old valuation_score, P3.0 historical composites and therefore momentum baselines.

3. B — OD4 telemetry should definitely be implemented

This is low-risk and worthwhile even if A takes time.

The approved P3.5 contract already has deterministic R7 semantics. Turn that into a committed command/report rather than recurring hand-written SQL.

I would produce one immutable record per production snapshot containing:

evaluated universe N;
valuation-score non-NULL N / %;
NULL/Unknown peer-group N / %;
sector-level evaluated N / scored N / coverage;
which sectors qualify for the n >= 20 test;
PASS/FAIL for each OD4 subcondition;
prior qualifying production snapshot date;
whether the two-consecutive-snapshot requirement is satisfied;
reason distribution: NO_GROUP, INSUFFICIENT_BENCHMARK, absolute-metric missingness.

Crucially, this tool should measure only. It should not activate P3.0 automatically.

P3.5 currently remains dormant precisely because those thresholds fail. 
P3_5_R0_evidence(1)

Governance

No methodology review needed.

It is implementation of an already approved measurement contract.

4. C — deepen the orthogonal valuation surface, but be selective

This can add substantial user value while P3.5 remains dormant.

Good candidates:

richer valuation profile explanations;
benchmark sample size / reliability visibility;
“why valuation unavailable?” summaries;
ranking-result or LLM-pack valuation commentary;
separate screens for specific valuation phenomena;
coverage dashboards by sector/industry/peer group;
distributions of valuation percentile / score among covered issuers;
explicit comparison of absolute vs relative valuation evidence.
Screens

New screens are reasonable if they use already-approved persisted fields and do not change valuation_score semantics.

Examples:

CHEAP_HIGH_QUALITY
EXPENSIVE_HIGH_QUALITY
CHEAP_BUT_LOW_BENCHMARK_CONFIDENCE
VALUATION_UNAVAILABLE
VALUATION_PARTIAL

But each substantive screen calibration should still go through its normal task-level review. Avoid proliferating overlapping screens merely because they are easy to build.

LLM-pack enrichment

Also worthwhile, provided the pack clearly distinguishes:

observed valuation metrics;
peer-relative percentile;
reliability/sample size;
missingness reasons;
valuation status.

It should never turn NULL valuation into an inferred judgment.

Governance

Generally plain implementation, assuming:

no new scoring;
no changes to P3.2/P3.3 computation;
no new fallback;
no effect on composite_score;
no methodology-version change.
5. D — do not introduce a peer→industry/sector fallback merely to raise coverage

This needs methodology review.

There is also an important distinction from the wording in your question: P3.3 created a schema capable of carrying both dimension families, but the approved implementation computes/populates the configured dimension and leaves the non-declared family NULL. The historical profile logic was deliberately designed around that persisted populated-family state.

So a rule such as:

peer group unavailable → use industry → otherwise sector

is not just filling data. It changes the definition and comparability of valuation_score.

That raises several methodological problems:

names would be benchmarked against different economic populations;
reliability/sample-size distributions change;
score meaning becomes conditional on mapping availability;
missing peer-group status would itself select the benchmark methodology;
historical scores could change if classification improves later.
If you eventually want D

Treat it as a separate valuation-methodology gate, not as remediation.

I would require empirical comparison of at least:

peer-only;
industry-only;
deterministic hierarchical fallback;

with:

coverage;
benchmark sample sizes;
percentile stability;
sector distribution;
score rank correlation;
sensitivity of individual names;
historical stability/PIT effects.

Only then decide whether a fallback is methodologically superior.

Do not use “it gets us above 70%” as the justification.

6. E — add a classification remediation queue

I would fold this into A+B.

A useful operational artifact would identify the biggest sources of missing peer classification:

source classification missing entirely;
industry present but no industry→peer mapping;
mapping conflict;
unsupported issuer type;
ADR/class structure issue;
stale governance entry;
true unclassifiable case.

That turns NO_GROUP = 581 from one aggregate problem into actionable categories.

It also lets you distinguish:

mapping coverage problem

from

taxonomy design problem

from

legitimate no-peer population.

That distinction may ultimately matter more than the raw 70% threshold.

Recommended roadmap

I would sequence it:

P3.6A — Classification coverage audit + governed mapping remediation

Then:

P3.6B — OD4 coverage telemetry / gate dashboard

These can effectively be one milestone with two workstreams.

In parallel, a small:

P3.7 — Orthogonal valuation usability

could improve profiles, reports and LLM packs without touching methodology.

Leave:

P3.5 — dormant

until the unchanged OD4 measurement produces two genuinely qualifying production snapshots.

And leave:

hierarchical benchmark fallback / alternate valuation-score methodology

behind a separate methodology review.

Bottom line

The project does not need to sit idle.

The highest-value move is to improve the quality and governance of issuer classification, not to loosen valuation methodology. That directly attacks the dominant NO_GROUP limitation while preserving every P3.5 contract. The OD4 telemetry should be institutionalized alongside it so progress is measurable and auditable. Orthogonal valuation usability can continue independently.

I would not alter the valuation benchmark dimension or introduce fallback scoring until classification remediation has been attempted and its effect measured.
