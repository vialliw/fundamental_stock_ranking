1. Yahoo/yfinance classification vs Finviz vs SIC

For equity peer benchmarking, Yahoo/yfinance is conceptually much closer to Finviz than to raw SEC SIC.

SEC says SIC is used to indicate a filer’s type of business and, operationally, to assign Corporation Finance review responsibility. It was not designed as a public-equity relative-valuation peer taxonomy. 
Securities and Exchange Commission
+1

Yahoo’s sector/industry taxonomy is explicitly equity-market oriented. Current yfinance exposes Sector and Industry objects and industry keys such as airlines, semiconductors, auto manufacturers, auto/truck dealerships, multiple REIT categories, specialty chemicals, etc. 
ranaroussi.github.io
+1

So economically:

Source	Strength for peer valuation	Main weakness
SEC SIC	Stable, authoritative issuer business code	Often too broad/administrative for investment peers
Yahoo/yfinance	Market-oriented, fairly granular industries, already covers your universe	Provider-controlled taxonomy, not inherently historical/PIT
Finviz	Also market-oriented and fairly granular	New external dependency + identity/licensing/fetch work

Between Yahoo and Finviz, I would now strongly prefer testing Yahoo first, because you already possess it, it is keyed to the same universe, and you have retrieval provenance.

I would not assume Yahoo is inherently better than Finviz economically. They are broadly the same class of solution: maintained equity-sector/industry taxonomies. The right question is which produces more coherent valuation peer sets for your universe.

2. Does “already fetched and stored” solve the licensing issue?

It solves a lot of the engineering and provenance problem. It does not automatically solve the rights/terms question.

The yfinance project states that it is unofficial, intended for research/educational purposes, and that Yahoo Finance data usage is subject to Yahoo’s terms; it specifically describes the Yahoo Finance API as intended for personal use. 
ranaroussi.github.io

Yahoo’s current general terms also restrict automated data collection without prior permission and contain restrictions around reuse, especially commercial reuse or building substitute databases/services. 
legal.yahoo.com
+1

For your stated case—ordinary private, non-commercial research—the practical situation is materially better than building a commercial redistribution product. But I would not interpret “we already downloaded it” as converting it into unrestricted data.

So my governance treatment would be:

retain source = yfinance/Yahoo;
retain retrieved_at;
keep it internal to the research system;
do not redistribute Yahoo classification data as a standalone dataset;
do not represent it as your owned taxonomy;
if the project later becomes commercial/client-facing, re-review data rights.

This is not legal clearance; it is the appropriate engineering/governance posture given the source terms.

3. The three structural options
(c) Yahoo as challenger/evidence for SIC→peer_group remediation
Recommended first move

This is now clearly the best first step.

You already have:

ticker → Yahoo sector / Yahoo industry

and:

ticker → SIC → existing peer_group

For the 581 NO_GROUP names, join those datasets and ask:

For each missing SIC, what Yahoo industries do the affected issuers belong to?

This produces an extremely useful diagnostic.

The important part: aggregate by SIC

Suppose SIC 7372 has 25 unmapped issuers.

If Yahoo says:

23 = Software—Application
2 = Software—Infrastructure

then mapping that SIC into an existing software peer group may be straightforward.

But if Yahoo says:

8 Software—Application
7 Software—Infrastructure
5 Information Technology Services
5 Internet Content

then the result tells you something more important:

the SIC itself is too coarse to support one reliable peer_group mapping.

That prevents you from making a bad mechanical YAML fix.

So Yahoo becomes both:

a source of suggested mappings, and
a test of whether SIC-level mapping is structurally valid.
Methodology review?

Normally no, provided Yahoo is supporting evidence and you continue applying the existing taxonomy/mapping rules.

You are repairing missing classifications, not changing how valuation is calculated.

I would still govern the mapping additions and test their effects, but it is upstream data-quality remediation.

(a) Replace sector/industry with Yahoo, retain SIC-derived peer_group

I would not make this the first move.

It sounds conservative because peer_group stays unchanged, but it can create a hierarchy inconsistency:

Yahoo sector → Yahoo industry → SIC-derived peer_group

Those three labels may no longer describe one coherent taxonomy tree.

Example:

Yahoo sector: Technology
Yahoo industry: Software—Infrastructure
existing SIC peer_group: some broader “Application Software” or even another branch

Then profiles and benchmark outputs show labels that look hierarchical but were actually generated independently.

It also affects more than display in your system. Sector/industry are used for group ranks, best_in_*, benchmark metadata and other ranking surfaces. Changing them can alter derived outputs even if composite_score itself does not change.

Methodology review?

I would classify this as methodology-sensitive.

It may not require a full P3.5-style score-formula review, but it should definitely get a governed classification/methodology review because it changes:

sector ranks;
industry ranks;
best_in_sector / best_in_industry;
benchmark populations wherever sector/industry are used;
profile and export semantics.

So I would not call (a) a plain data-source substitution.

(b) Yahoo industry becomes peer_group

This is the most interesting long-term candidate.

And it definitely requires methodology review.

It directly changes the population used to calculate P3.3 relative valuation. That changes:

each metric percentile;
observation_n;
reliability;
valuation_score;
valuation_status;
VALUE_TRAP;
OD4 coverage;
eventually P3.0 composite.

So this is not remediation. It is a new peer-benchmark methodology.

Is Yahoo industry potentially suitable as peer_group?

Yes—more plausibly than raw SIC.

The current Yahoo/yfinance industries are granular enough that many are economically sensible peer groups: airlines, semiconductors, auto dealerships, specialty retailers, REIT subtypes, etc. 
ranaroussi.github.io

I would therefore not dismiss:

peer_group = Yahoo industry

as too coarse.

It deserves a challenger study.

But it should win because it gives better peer comparability, not because it pushes coverage from 29.5% above 70%.

4. PIT and identity: your existing setup materially improves the case

Yes—substantially.

Compared with adopting Finviz from scratch, you already have two important pieces.

Identity

Your price pipeline already retains:

internal ticker ↔ provider_symbol

That reduces the security-matching problem considerably.

You should still handle:

ticker changes;
multiple share classes;
ADRs;
delistings;
reused symbols;

but you are not starting from a new vendor-symbol reconciliation problem.

That is a major advantage over adding Finviz.

PIT provenance

You already have classification records with retrieved_at.

That means you can model:

“This is the Yahoo classification that our system observed on date X.”

That is much better than importing Yahoo today and pretending the classification applied historically.

For future snapshots, this gives you a natural slowly-changing history:

provider_symbol	sector	industry	retrieved_at
XYZ	Technology	Software—Application	2026-10-01
XYZ	Technology	Software—Infrastructure	2027-03-15

Then a PIT lookup can use:

latest classification observation with retrieved_at <= analysis_date

subject to whatever availability semantics you approve.

One important limitation

retrieved_at proves when you observed Yahoo's classification, not necessarily when Yahoo changed it economically.

So it is safe for:

“what classification did our system know by this date?”

but it does not magically reconstruct Yahoo classifications before your first stored observation.

For historical anchors before your classification archive began, you must either:

treat classification as unavailable, or
explicitly approve a historical backfill policy.

Do not simply project today's Yahoo industry backwards.

What I recommend now
Phase 1 — no methodology change

Build a Yahoo classification challenger/audit against the existing SIC mapping.

For every evaluated security, produce:

SIC;
existing sector;
existing industry;
existing peer_group;
Yahoo sector;
Yahoo industry;
Yahoo retrieved_at;
mapped/unmapped status.

Then for each SIC calculate:

number of issuers;
number currently NO_GROUP;
number of distinct Yahoo industries;
dominant Yahoo industry;
dominance percentage;
entropy/disagreement measure;
candidate existing peer_group;
disposition:
MECHANICAL_MAP
REVIEW_REQUIRED
SIC_TOO_BROAD
MISSING_SIC
IDENTITY_EXCEPTION.

This could make P3.6 much smaller and much smarter.

Particularly useful rule

Do not automatically map:

SIC → Yahoo industry of one representative company.

Require consistency across issuers sharing that SIC.

For example, a sensible mechanical threshold might eventually be something like:

≥90% of issuers under that SIC agree on an economically equivalent Yahoo industry/peer-group destination

—but that threshold itself should be pinned by the P3.6 spec, not invented during remediation.

Then run a Yahoo-as-peer challenger

Without changing production P3.3, calculate an experimental set of:

relative valuation using Yahoo industry as benchmark group.

Compare against the existing peer groups on the subset where both exist.

I would measure:

coverage;
median group size;
groups with n < 5;
reliability distribution;
valuation_score coverage;
percentile correlation;
valuation_score rank correlation;
largest percentile disagreements;
sector concentration;
economically questionable peers;
score stability across multiple stored Yahoo snapshots.

This gives you evidence for whether option (b) deserves its own methodology gate.

Governance summary
Option	Recommendation	Methodology review?
(c) Yahoo as evidence for SIC YAML remediation	Do first	No, assuming existing mapping semantics preserved
Audit Yahoo-vs-SIC coverage	Do first	No
Store/version Yahoo classification observations	Do	No; data-governance/PIT spec
(a) Replace sector/industry with Yahoo, retain SIC peer_group	Not first choice	Yes / methodology-sensitive review because group ranks and benchmark surfaces change
(b) Yahoo industry = peer_group	Strong challenger candidate	Yes, definitely
Yahoo fallback only when SIC peer_group missing	Avoid as quick fix	Yes; creates conditional benchmark methodology
Project today's Yahoo classification backward historically	Avoid	Yes, plus PIT governance
Bottom line

The new fact changes my recommendation materially.

I would not bring Finviz into the project yet.

You already possess a market-oriented Yahoo classification dataset covering the same universe, with compatible ticker identity and observation timestamps. That removes most of the practical reason to introduce a second external equity-classification provider.

The next best step is:

Yahoo challenger audit → targeted SIC YAML remediation.

That is low-risk, likely mostly mechanical for some large fraction of the missing population, and requires no P3.5 methodology change.

At the same time, use the exact same dataset to test the more ambitious hypothesis:

“Yahoo industry is a better peer_group than our SIC-derived peer_group.”

If the evidence supports that, open a separate methodology gate for option (b). Do not mix that experiment into the remediation work.
