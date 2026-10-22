Question A — what would P3.6 actually buy you?

The first version of P3.6 should be much smaller than “redesign our classification system.”

Given your actual chain:

SEC SIC → sic_sectors.yaml → sector / industry / peer_group

the dominant 51.6% NO_GROUP problem is likely tractable in two layers:

Mechanical coverage gaps — a SIC exists for the issuer, but that SIC is absent from the YAML or has sector/industry but no peer_group.
Real taxonomy judgments — a SIC category is too broad or heterogeneous to map safely to one peer group.

The first category is mostly data-maintenance work. The second is the genuinely difficult part.

What I would make P3.6

I would not start by authorizing hundreds of new mappings. I would make phase 1 an audit + remediation queue.

For every evaluated issuer with peer_group = NULL/Unknown, produce something like:

SIC	SIC description	issuer count	sector mapped?	industry mapped?	peer_group mapped?	candidate action
1234	…	37	yes	yes	no	likely mechanical
5678	…	22	no	no	no	taxonomy review
NULL	—	18	no	no	no	upstream SIC problem

Then collapse by unique SIC, not by issuer.

That matters because the 581 unmapped issuers may reduce to a much smaller number of missing SIC mappings. Until that inventory exists, I would not assume this is a 581-company manual-classification project.

Realistic effort

I would expect three buckets:

Easy: existing SIC meaning maps cleanly to one of your existing peer groups. Add YAML entry + provenance + tests.
Moderate: SIC maps cleanly to sector/industry but peer-group choice requires a short documented rule.
Hard: SIC is economically heterogeneous, issuer has no usable SIC, or one SIC contains companies that should not be valuation peers.

The audit tells you the mix.

If, for example, 70–80% of the missing issuer population is concentrated in 20–40 unmapped SICs with obvious existing peer-group destinations, then P3.6 could be a fairly modest curation milestone rather than major taxonomy research.

If instead hundreds of SICs are sparse and ambiguous, then the problem is genuinely harder.

Does the audit alone give most of the value?

Yes — I would do the audit first even if you stop there.

It answers the important questions you currently cannot answer:

How many unique SICs cause the 581 missing peer groups?
How concentrated is the problem?
How much is “missing YAML row” versus “taxonomy ambiguity” versus “missing SIC”?
What maximum coverage gain is obtainable through straightforward additions?
Which 10–20 mappings would improve the most issuers?
Are there legitimate populations that should remain Unknown?

That is enough to tell you whether remediation is a one-week curation exercise or a substantial classification project.

So I would split A into:

P3.6-R0/Audit → decision → P3.6 remediation only if warranted.

The audit does not need methodology review. Extending the existing SIC→existing-taxonomy mapping under the existing rules generally does not need a new valuation methodology review either, provided you are fixing coverage rather than changing the meaning of the taxonomy.

Question B — should you simply use Finviz classification?

There is a serious case for evaluating it, but I would not directly replace your current taxonomy yet.

One correction first: current Finviz is broader than “~60 industries.” Its live group screener currently exposes 11 sectors and roughly 130+ industries; the current industry table reaches at least 132 categories. Categories include fairly specific groups such as Regional Banks, Semiconductors, Auto & Truck Dealerships, Biotechnology, Airlines, REIT subtypes, etc. 
Finviz
+2

Finviz itself describes industry as the smaller subdivision of sector based on companies' products and services. 
Finviz

That makes Finviz more interesting as a peer taxonomy than I would judge from a 60-industry structure.

What you gain with Finviz
1. Much better operational coverage

Finviz already classifies securities listed on the US exchanges it covers—NASDAQ, NYSE and AMEX. 
Finviz
+1

So instead of:

issuer SIC → maintain our own mapping → peer group

you could have:

listed security → Finviz sector / industry

That likely removes a large amount of local SIC-maintenance burden.

2. A maintained equity-oriented taxonomy

This is important.

SIC is fundamentally an establishment/business-activity classification. It was not designed to answer:

“Which stocks should I compare this company's EV/EBITDA against?”

Finviz's taxonomy is explicitly stock-market oriented. For peer-relative valuation, categories such as:

Banks — Regional
Semiconductors
Software categories
Auto Manufacturers
Auto & Truck Dealerships
Biotechnology
REIT categories
Oil & Gas subindustries

are often closer to the economic comparison you want than a raw SIC bucket.

3. Simpler ongoing maintenance

Finviz maintains issuer classifications. Your project would consume rather than continually curate much of the taxonomy.

They also now expose official CSV/API workflows to Elite users, so technically you would not need to rely on HTML scraping. Finviz explicitly advertises APIs and automated workflows for recurring processes. 
elite.finviz.com
+1

That substantially improves the engineering proposition.

What you lose / what becomes harder
1. You give up control over taxonomy changes

Today sic_sectors.yaml is version-controlled. A classification change is visible in Git and governed by you.

With Finviz, an issuer may move industry because Finviz changes its classification, possibly without giving you a historical effective date or a taxonomy-version change log.

That is a major issue for your PIT discipline.

For current screens this may be tolerable.

For:

historical relative valuation → P3.0 historical composite → momentum baseline

it matters considerably.

You would need to snapshot Finviz classifications yourself by observation date.

Do not assume that today's Finviz industry was also its historical classification.

2. Licensing becomes a real dependency

Finviz now provides official API/export access, which is preferable to scraping. But its Elite offering is described as a single-user license, and its FAQ also states that it is not allowed to sell raw historical data to third parties. 
elite.finviz.com
+1

Those facts do not establish that your intended storage, automated reuse, derived-product use, redistribution, or long-term retention is licensed.

So I would distinguish:

Bad route: scrape Finviz HTML and silently make it a production master-data dependency.

Potentially acceptable route: use an official Finviz API/export under terms that explicitly permit your intended automated usage and retention.

Before adopting it as persistent classification infrastructure, I would get that usage right clarified rather than infer it from ordinary Elite access.

3. Ticker identity still needs governance

Finviz covers companies listed on US exchanges, including foreign issuers trading there, but the integration identifier is still effectively market/ticker oriented. 
Finviz

Your system will still need reconciliation for:

ADRs;
multiple share classes;
symbol changes;
mergers;
ticker reuse;
foreign issuers;
securities versus issuer identity.

For a current dashboard, ticker matching may be adequate.

For historical PIT ranking, it is not enough to say:

today's ticker XYZ = Finviz XYZ.

You need a stable issuer/security identity bridge.

Could Finviz industry itself become peer_group?

Possibly, yes. I would test this rather than assuming it is too coarse.

With roughly 130 current industry groups, Finviz industry is already granular enough that many categories look economically plausible as valuation peer groups. 
Finviz
+1

I see three possible designs.

Option 1 — Finviz only supplies sector + industry; retain your peer_group

This is the lowest-risk adoption.

Finviz becomes another classification source:

Finviz industry → governed mapping → your peer_group

You gain much of its coverage and maintenance benefit while preserving your existing valuation methodology.

This is probably the best first experiment.

Option 2 — Finviz industry = peer_group

This is technically attractive and may turn out to be methodologically better.

But it is a methodology change.

You would be changing the comparison population underlying:

P3.3 relative percentiles;
observation counts;
benchmark reliability;
valuation_score;
VALUE_TRAP;
eventually P3.5 composite.

That requires a separate methodology review before adoption.

Option 3 — Finviz industry plus custom refinements

For example:

Finviz industry → peer group directly for most industries
special governed split for a few economically heterogeneous categories

This may ultimately be strongest, but also requires methodology review because it defines a new peer benchmark taxonomy.

I would not do an immediate wholesale Finviz migration

Instead, I would run a classification challenger study.

Take your 1,125-name universe and acquire a legitimate Finviz classification snapshot. Then compare:

Current SIC-derived sector / industry / peer_group.
Finviz sector / industry.
Finviz industry treated experimentally as peer group.

Measure:

coverage;
number and distribution of groups;
median group size;
groups below min_benchmark_observations=5;
per-sector coverage;
valuation_score coverage;
NO_GROUP;
observation_n/reliability distribution;
mapping disagreement;
resulting percentile rank correlation;
large individual percentile changes;
whether economically strange peer sets appear.

The point is not:

“Does Finviz get us above OD4?”

The question is:

“Does Finviz produce a better, stable and defensible peer benchmark?”

If yes, OD4 improvement follows legitimately.

A useful hybrid path

I think there is a particularly good route you have not explicitly separated:

Use Finviz as a challenger/reference source for P3.6, not immediately as production truth.

For every missing SIC mapping:

query/reference the Finviz sector/industry;
compare it with SIC description and existing taxonomy;
map into your existing peer-group vocabulary where obvious;
record the external classification as provenance/evidence.

This can make the mechanical YAML remediation dramatically easier without coupling production to Finviz availability or licensing indefinitely.

It also lets you discover whether Finviz consistently gives better economic classifications.

If the challenger study later proves Finviz industry itself is superior, then you can open the methodology migration separately.

Governance classification
Change	Methodology review?
Audit unmapped SICs	No
Add missing SIC→existing peer-group mappings under existing rules	Usually no
Use Finviz as evidence to help curate existing mappings	Usually no, assuming permitted data usage
Replace current sector/industry source with Finviz but preserve existing peer_group semantics	Task-level architecture/data review; potentially methodology-sensitive because other surfaces use classifications
Make Finviz industry the P3.3 peer_group	Yes
Recompute historical valuation using a new taxonomy	Yes, with explicit PIT/version migration
Add Finviz/industry fallback only when SIC peer_group is missing	Yes — conditional benchmark selection changes score semantics
My preference

I would do this in order:

Run the P3.6 audit only.
Determine how many unique SIC mappings explain the 581 NO_GROUP issuers.
In parallel, obtain a legitimate Finviz export/API snapshot and use it as a challenger.
If most missing SICs map cleanly into your existing taxonomy, complete the mechanical remediation and stop there.
If the audit reveals the SIC model itself is structurally poor, run a formal SIC vs Finviz classification methodology study.
Only then consider replacing the peer-group taxonomy.

So: P3.6 need not be large. Its first stage could be a small diagnostic that tells you whether the rest of the problem is easy.

And Finviz is credible enough that I would benchmark it seriously, particularly because its present industry taxonomy is substantially more granular than ~60 categories. But I would not make it production truth—or make Finviz industry equal peer_group—without the challenger analysis, PIT design, identity bridge, and licensing confirmation.
