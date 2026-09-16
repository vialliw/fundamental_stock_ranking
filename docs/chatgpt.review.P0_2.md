P0.2 review: ACCEPTED.

The architecture and implementation satisfy the P0.2 objective:

* investment-oriented sector taxonomy implemented
* SIC metadata separated from investment classification
* sector → industry → peer_group hierarchy implemented
* Unknown classifications remain explicit
* Unknown is no longer treated as a real peer group
* peer_group_rank / peer_group_count are suppressed for Unknown
* classification validation integrated into the pipeline
* 67 unit tests pass
* full 1,126-security run passes
* fake Unknown peer groups = 0

The following coverage figures are acceptable for P0.2 but should be treated as known limitations, not as evidence that classification is complete:

* sector: 91.0%
* industry: 60.2%
* peer group: 48.5%

Do NOT spend the next task simply trying to increase coverage.

Proceed to P0.3 — benchmark integrity.

## P0.3 objective

Ensure every sector-, industry-, and peer-relative metric is calculated against the correct population and never silently falls back to an unrelated population.

For every relative metric, make the benchmark provenance explicit:

* benchmark level: PEER_GROUP / INDUSTRY / SECTOR / GLOBAL / NONE
* benchmark group
* benchmark sample size

If peer_group is Unknown:

* peer-relative metric = NULL
* peer_group rank = NULL
* peer_group count = NULL

If an explicit fallback is used, the resulting metric must identify the actual benchmark level used.

Do not call an industry/global metric a peer metric.

## Validation required

Produce distributions showing:

* benchmark level used for each relative metric
* sample-size distribution
* number of peer metrics with valid peer groups
* number of industry metrics with valid industry groups
* number of sector metrics with valid sectors
* number of silent fallbacks = MUST BE ZERO

Also inspect representative companies from:

* Technology
* Healthcare
* Financials
* Industrials
* Energy
* Materials
* Consumer
* Utilities

Do not modify:

* fundamental scoring formula
* fundamental momentum
* valuation
* quality/risk classification

Acceptance criteria:

[ ] No silent benchmark fallback
[ ] Benchmark level is explicit
[ ] Benchmark group is explicit
[ ] Benchmark sample size is explicit
[ ] Unknown peer groups never generate peer-relative metrics
[ ] Relative ranks are calculated only against the intended population
[ ] Tests added for Unknown/small/normal peer groups
[ ] Full local pipeline passes

Report the implementation and validation evidence before proceeding to P0.4.
