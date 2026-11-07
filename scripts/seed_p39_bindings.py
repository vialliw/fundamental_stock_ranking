"""P39-T2 (+F1) — seed the class-binding registry for the frozen
91-ticker P3.8 ledger population (spec v4 R1/R2/R9).

Evidence was researched offline from the issuers' own SEC filings
(winning P3.8 acquisition doc + latest pre-cutoff 10-K/20-F per CIK;
documents cached + sha256'd under %TEMP%/p39/docs/). The CURATED table
below is the per-class adjudication produced by that research
(reviewer: "executor-B research"):

- 'L' LISTED_TICKER — verifiable class/ticker identity from the
  filing's Section-12(b) cover (Security12bTitle + TradingSymbol +
  SecurityExchangeName, member-dimensioned or class-title matched).
- 'C' CONVERTIBLE_EQUIVALENT — documented direction + ratio +
  restrictions + economic rights (bare "1:1" claims were rejected).
- 'E' UNLISTED_EQUIVALENT — documented identical economic rights.
- 'N' UNLISTED_NONBINDING — adjudicated non-binding with reason.
- 'U' UNRESOLVED_EVIDENCE — written as NONBINDING (fail closed);
  verdict stays unresolved, no review (pending).

Tuple: (kind, target, direction, ratio, restrictions, rights,
        doc('W'=winning | 'K'=10-K | 'A'=alt doc), note)

P39-T2-F1 (orchestrator rulings R-P39-1/2/3):
- R-P39-1 NO SELF-APPROVAL: this seeder writes ZERO binding_reviews
  rows for valuation-authorizing bindings (LISTED_TICKER,
  CONVERTIBLE_EQUIVALENT, UNLISTED_EQUIVALENT). Those rows are
  inserted PENDING certification; the approver (P39-T2-CERT) verifies
  each packet and writes the APPROVED reviews. This seeder emits
  data/output/p39_review_packets.json — one packet per authorizing
  binding with evidence {accn, section, sha256, accepted_at} and the
  quoted supporting passage extracted from the cached EDGAR doc.
- NONBINDING rows keep an informational review (our documented call):
  decision APPROVED, reviewer "executor-B research", review_at = true
  write time (post-cutoff — invisible at the 2026-10-30 baseline).
  The type is non-authorizing so the approval can only move a class
  from "unresolved" to "documented-excluded" — fail-closed direction,
  never enables a valuation leg. UNRESOLVED ('U') rows get NO review.
- R-P39-3 Zillow CLASS_B re-cited: the FY2015 10-K
  (accn 0001193125-16-461241) contains the Class B -> Class A
  conversion clause verbatim; the prior 10-K citation had none.
- Advisory fixes: BRK Class B target = 'BRK-B' (market_prices feed
  convention; cover TradingSymbol is 'BRK.B'); the 5 CIKs whose
  latest 10-K is the winning doc (k10='same-as-winning') now resolve
  their citation instead of emitting zero-row PENDING verdicts
  (EL/FLWS/MSGE/TEAM/UNF CLASS_B get explicit rows).

P39-T2-F2 addendum (orchestrator residual rulings from P39-T2-D):
- AZN ORDINARY re-cited (append-only): P39-T2-CERT rejected
  P39S1-0000901832-ORDINARY — the cited 20-F registers 'Ordinary
  Shares of 25c each' on NYSE but its TradingSymbol cell is blank
  (dei NoTradingSymbolFlag=true; all dei:TradingSymbol values are
  AZN debt notes). The 2026-02-02 direct-listing 6-K
  (accn 0001654954-26-000792, doc a2714r.htm, accepted
  2026-02-02T12:25:40Z — pre-cutoff) states verbatim that
  AstraZeneca ordinary shares trade on the NYSE 'under the ticker
  symbol "AZN"'. The replacement row mints a NEW binding_id
  (P39F2-...) with supersedes -> the rejected row, which stays in
  the registry untouched (append-only).
- H CLASS_B missed-candidate recovery: the cached Hyatt FY2025 10-K
  (accn 0001468174-26-000007) documents B->A conversion verbatim —
  'Class B common stock were converted on a share-for-share basis
  into shares of Class A common stock' + holder-conversion
  risk-factor language + charter retirement mechanics. The
  CONVERTIBLE_EQUIVALENT row mints a NEW binding_id superseding the
  prior NONBINDING row.
- F2 emits review packets for both new rows
  (certification_state=PENDING_CERTIFICATION); certification itself
  is a separate independent re-verification pass.

Usage:
    python scripts/seed_p39_bindings.py --db <path> [--emit-only]
"""
from __future__ import annotations
import argparse, html, json, os, re, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import duckdb  # noqa: E402
from stock_fundamental.valuation.bindings import (  # noqa: E402
    insert_class_bindings, insert_binding_reviews,
    VALUATION_AUTHORIZING_TYPES as AUTHORIZING)

EVID = r"C:\Users\user\AppData\Local\Temp\p39\evidence.json"
ACCP = r"C:\Users\user\AppData\Local\Temp\p39\acceptance.json"
CLSS = r"C:\Users\user\AppData\Local\Temp\p39\classes.json"
MANI = r"data\output\p38_manifest_c.json"
OUT_J = r"data\output\p39_seed_verdicts.json"
OUT_M = r"docs\tasks\P3.9_seed_verdicts.md"
RECOVERED = {"JD", "YMM", "NWS", "NWSA", "RNGR", "STZ"}
REV = "executor-B research"
SRC = "P39-T2-seed"

COVER = "Cover page — securities registered under Section 12(b) (Security12bTitle/TradingSymbol/SecurityExchangeName)"
EQNOTE = "Equity/capital-stock note — class conversion terms"

# fmt: off
# per (cik): {label: (kind, target, dir, ratio, restrict, rights, doc, note)}
T = {
"0001957489": {"CLASS_A": ("C","ABLV","CLASS_A->CLASS_B",1,"at holder option; auto-converts to B on non-affiliate sale/transfer","ordinary share economics; converts into the listed class", "W","unlisted A; converts into listed B"),
               "CLASS_B": ("L","ABLV",None,None,None,"Class B ordinary shares registered 12(b), Nasdaq", "W","listed class")},
"0001559720": {"CLASS_A": ("L","ABNB",None,None,None,"Class A common registered 12(b)", "W","listed"),
               "CLASS_B": ("C","ABNB","CLASS_B->CLASS_A",1,"convertible at holder option; auto-converts on non-permitted transfer","identical rights except voting/conversion","K","B->A 1:1 documented"),
               "CLASS_H": ("C","ABNB","CLASS_H->CLASS_A",1,"converts to A only upon sale to a non-subsidiary person; held by Host Endowment subsidiary","no votes; economic rights per share-for-share conversion","K","H->A documented with restriction")},
"0001467373": {"CLASS_A": ("L","ACN",None,None,None,"Class A ordinary registered 12(b), NYSE","W","listed"),
               "CLASS_X": ("N",None,None,None,None,"issuer may redeem any Class X share at its option for par value; redemption/exchange to A is issuer-elective — no holder-equivalent right to A","W","redeemable at issuer option (par), not equivalent")},
"0000091142": {"COMMON": ("L","AOS",None,None,None,"Common Stock registered 12(b), NYSE","W","listed common"),
               "CLASS_A": ("C","AOS","CLASS_A->COMMON",1,"convertible to Common one-for-one; non-voting-trust shares auto-exchange","equal dividend rights documented","K","A->Common documented")},
"0000901832": {"ORDINARY": ("L","AZN",None,None,None,"Ordinary shares directly listed NYSE eff. 2026-02-02; ADR programme terminated (Form 25, ADS delisted Nasdaq 2026-01-30)","A","F2 re-citation: direct-listing 6-K (2026-02-02) states ordinary shares trade on NYSE under ticker symbol \"AZN\"; supersedes rejected P39S1 row (20-F had blank TradingSymbol cell)")},
"0001937926": {"CLASS_A": ("L","BAM",None,None,None,"Class A Limited Voting registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Class B held by BN; exchangeable for Class A or BN Class A at relative market values — no fixed equivalence documented","K","market-value exchange, not fixed equivalence")},
"0001958140": {"CLASS_A": ("L","BATRA",None,None,None,"Series A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","BATRA","CLASS_B->CLASS_A",1,"at option of the holder","Series B converts into Series A; same economic rights class","K","B->A documented"),
               "CLASS_C": ("L","BATRK",None,None,None,"Series C common registered 12(b), Nasdaq","W","listed (no price feed in dataset)")},
"0000729580": {"CLASS_A": ("L","BELFA",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed (no price feed)"),
               "CLASS_B": ("L","BELFB",None,None,None,"Class B common registered 12(b), Nasdaq","W","listed")},
"0000012208": {"CLASS_A": ("L","BIO",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("L","BIO.B",None,None,None,"Class B common registered 12(b), NYSE","W","listed (no price feed); B also converts 1:1 into A at option per equity note")},
"0001067983": {"CLASS_A": ("L","BRK.A",None,None,None,"Class A common registered 12(b), NYSE","W","listed (no price feed); A converts 1500:1 into B at option"),
               "CLASS_B": ("L","BRK-B",None,None,None,"Class B common registered 12(b), NYSE (cover TradingSymbol 'BRK.B'; market_prices feed keys 'BRK-B' — 3,030 rows)","W","listed; feed-convention ticker BRK-B (Challenger A-2 fix)")},
"0001031308": {"CLASS_B": ("L","BSY",None,None,None,"Class B common registered 12(b), Nasdaq","W","listed"),
               "CLASS_A": ("N",None,None,None,None,"unlisted Class A; no conversion/equivalence documented in reviewed filings","K","no documented equivalence")},
"0001494259": {"CLASS_A": ("L","CARG",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","CARG","CLASS_B->CLASS_A",1,"at holder option at any time or automatically on charter events (death/transfer)","identical rights except voting/transfer","K","B->A documented")},
"0000887733": {"COMMON": ("L","CENT",None,None,None,"Common Stock registered 12(b), Nasdaq (CENT voting common)","W","listed"),
               "CLASS_A": ("L","CENTA",None,None,None,"Class A common registered 12(b), Nasdaq (non-voting)","W","listed"),
               "CLASS_B": ("C","CENT","CLASS_B->COMMON",1,"convertible at any time into one share of common stock at holder option; not listed and generally cannot be transferred unless converted","B votes capped (lesser of 10/sh or 49%); converts into common","K","B->Common documented")},
"0001166691": {"CLASS_A": ("L","CMCSA",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","CMCSA","CLASS_B->CLASS_A",1,"convertible share-for-share into Class A subject to charter restrictions (Roberts family control class)","equal economic rights; 15 votes/share","K","B->A documented")},
"0001156375": {"CLASS_A": ("L","CME",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Class B not listed; transferable only with associated exchange trading rights (seat) — trading rights have substantial independent value; not economically equivalent to A","K","seat-bundled class, not equivalent"),
               "COMBINED:B+B1": ("N",None,None,None,None,"combined member: Class B share + B1 membership; cannot decompose; B shares nonbinding","K","combined member — excluded to avoid double count"),
               "COMBINED:B+B2": ("N",None,None,None,None,"combined member: Class B share + B2 membership; cannot decompose; B shares nonbinding","K","combined member — excluded to avoid double count"),
               "COMBINED:B+B3": ("N",None,None,None,None,"combined member: Class B share + B3 membership; cannot decompose; B shares nonbinding","K","combined member — excluded to avoid double count"),
               "COMBINED:B+B4": ("N",None,None,None,None,"combined member: Class B share + B4 membership; cannot decompose; B shares nonbinding","K","combined member — excluded to avoid double count")},
"0000317540": {"COMMON": ("L","COKE",None,None,None,"Common Stock registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","COKE","CLASS_B->COMMON",1,"convertible into Common share-for-share/one-for-one at holder option at any time","classes participated equally in all dividends >30yrs","K","B->Common documented")},
"0001769628": {"CLASS_A": ("L","CRWV",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","CRWV","CLASS_B->CLASS_A",1,"convertible at holder option one-to-one; auto-converts on non-permitted transfer and at charter events","identical rights except voting/conversion/transfer","K","B->A documented"),
               "CLASS_C": ("C","CRWV","CLASS_C->CLASS_A",1,"auto-converts one-to-one into A after full B conversion / charter events","identical rights except conversion/transfer","K","C->A documented")},
"0000911177": {"CLASS_A": ("L","CWST",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","CWST","CLASS_B->CLASS_A",1,"convertible into Class A share-for-share at option of the shareholder","identical rights except voting","K","B->A documented")},
"0001792789": {"CLASS_A": ("L","DASH",None,None,None,"Class A common registered 12(b), Nasdaq","K","listed; 10-K cited — winning 10-Q accepted post-cutoff-close"),
               "CLASS_B": ("C","DASH","CLASS_B->CLASS_A",1,"auto-converts into A on transfer subject to limited exceptions; converts en masse at Final Conversion Date","identical rights except voting/conversion","K","B->A documented")},
"0001467623": {"CLASS_A": ("L","DBX",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","DBX","CLASS_B->CLASS_A",1,"converts to A on transfers/sales subject to limited exceptions","liquidation and dividend rights substantially identical except voting","K","B->A documented")},
"0000028917": {"CLASS_A": ("L","DDS",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","DDS","CLASS_B->CLASS_A",1,"convertible at holder option at 1 Class B : 1 Class A share","identical economics except voting","K","B->A documented")},
"0001883685": {"CLASS_A": ("L","DKNG",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"unlisted 10-vote class; no conversion/equivalence documented in reviewed filings","K","no documented equivalence")},
"0001089063": {"CLASS_A": ("L","DKS",None,None,None,"Common Stock registered 12(b), NYSE (ClassA-tagged member)","W","listed common"),
               "CLASS_B": ("C","DKS","CLASS_B->CLASS_A",1,"convertible one-for-one into common stock at holder option; auto-converts on certain events","identical economics except voting","K","B->Common documented")},
"0001001250": {"CLASS_A": ("L","EL",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","EL","CLASS_B->CLASS_A",1,"convertible into Class A at holder option, in whole or part, at any time (1:1)","identical economics except voting","K","B->A documented")},
"0000922621": {"CLASS_A": ("L","ERIE",None,None,None,"Class A non-voting common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","ERIE","CLASS_B->CLASS_A",2400,"convertible at holder option at rate of 2,400 Class A per Class B share","sole voting power vested in Class B; economics via conversion","K","B->A 2400:1 documented")},
"0000037996": {"COMMON": ("L","F",None,None,None,"Common Stock registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","F","CLASS_B->COMMON",1,"convertible at any time into an equal number of shares of Common Stock for the purpose of effecting sale/disposition","equal economics except voting; conversion tied to disposition","K","B->Common documented")},
"0000798941": {"CLASS_A": ("L","FCNCA",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Class B registered under 12(g) only — not exchange-listed; no conversion/equivalence documented","K","12(g) unlisted, no equivalence")},
"0001579878": {"CLASS_A": ("L","FIG",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","FIG","CLASS_B->CLASS_A",1,"convertible into one share of A at holder option; auto-converts on transfer with limited exceptions","identical rights except voting/conversion/transfer","K","B->A documented")},
"0002064124": {"CLASS_A": ("L","FIGR",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("U",None,None,None,None,"Class B (controlling party 10-vote) — conversion to A observed but full terms not established in reviewed evidence","K","UNRESOLVED_EVIDENCE"),
               "COMMON": ("U",None,None,None,None,"Blockchain common stock — rights stated identical to A except voting; permanence/exchangeability to A not established","K","UNRESOLVED_EVIDENCE")},
"0002035149": {"CLASS_A": ("L","FLOC",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","FLOC","CLASS_B->CLASS_A",1,"Up-C: B share + Flowco LLC interest exchanges for Class A one-for-one or cash at Class A VWAP (issuer election); B held only by Continuing Equity Owners","B carries voting only; economics via paired LLC interest redeemable at A value","K","Up-C exchange documented")},
"0001084869": {"CLASS_A": ("L","FLWS",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","FLWS","CLASS_B->CLASS_A",1,"convertible into A one-for-one at any time; auto-converts on transfer (limited exceptions)","same rights except voting","K","B->A documented")},
"0001560385": {"COMMON": ("L","FWONA",None,None,None,"Series A Liberty Formula One common registered 12(b), Nasdaq","W","listed (no price feed)"),
               "CLASS_C": ("L","FWONK",None,None,None,"Series C Liberty Formula One common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Series B (10-vote) unlisted; no conversion/equivalence documented in reviewed filings","K","no documented equivalence")},
"0000104889": {"CLASS_B": ("L","GHC",None,None,None,"Class B common registered 12(b), NYSE","W","listed"),
               "CLASS_A": ("N",None,None,None,None,"unlisted Class A — equal dividend rights but superior voting (elects 70% board); no conversion documented","K","equal dividends, no conversion")},
"0002057463": {"CLASS_A": ("L","GLIBA",None,None,None,"Series A GCI Group common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","GLIBA","CLASS_B->CLASS_A",1,"convertible at any time at holder option into one share of Series A (GLIBA)","documented conversion into the listed class","K","B->A documented"),
               "CLASS_C": ("L","GLIBK",None,None,None,"Series C GCI Group common registered 12(b), Nasdaq","W","listed (no price feed)")},
"0001855612": {"CLASS_A": ("L","GRAB",None,None,None,"Class A ordinary registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","GRAB","CLASS_B->CLASS_A",1,"convertible into Class A at holder option 1:1; auto-converts on non-permitted transfer","equal ordinary economics; B restricted to Key Executives/Permitted Entities","W","B->A documented")},
"0001802255": {"CLASS_A": ("L","GRDN",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","GRDN","CLASS_B->CLASS_A",1,"auto-converts into equal number of A over 2-yr post-issuance period; board may accelerate","identical rights except pre-conversion transfer restrictions","K","B->A documented")},
"0001468174": {"CLASS_A": ("L","H",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","H","CLASS_B->CLASS_A",1,"B->A conversions occur under the Amended and Restated Global Hyatt Agreement / Amended and Restated Certificate of Incorporation; converted B shares must be retired and may not be reissued","B converts share-for-share into the NYSE-listed Class A — economic rights via the listed class","K","F2 missed-candidate recovery: 10-K documents B->A share-for-share conversions verbatim + holder-conversion risk-factor language + charter retirement mechanics (P39-T2-CERT adjudication); supersedes prior NONBINDING row")},
"0000048465": {"COMMON": ("L","HRL",None,None,None,"Common Stock registered 12(b), NYSE","W","listed common; two member QNames (voting/nonvoting) conflate under COMMON — completeness is an R8-inventory concern")},
"0000216085": {"COMMON": ("L","HVT",None,None,None,"Common Stock registered 12(b), NYSE","W","listed"),
               "CLASS_A": ("L","HVTA",None,None,None,"Class A common registered 12(b), NYSE","W","listed (no price feed)")},
"0001728688": {"CLASS_A": ("L","IIIV",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","IIIV","CLASS_B->CLASS_A",1,"Up-C: Class B exchanged for Class A one-for-one or cash at Class A VWAP on Common-Unit redemption","B carries voting; economics via paired Common Units redeemable at A value","K","Up-C exchange documented")},
"0000050493": {"CLASS_A": ("L","IMKTA",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","IMKTA","CLASS_B->CLASS_A",1,"convertible into A at holder option; auto-converts on transfer to non-eligible holders","A dividends/liquidation = 110% of B per certificate","K","B->A documented")},
"0000880117": {"COMMON": ("L","JBSS",None,None,None,"Common Stock registered 12(b), Nasdaq","W","listed common"),
               "CLASS_A": ("C","JBSS","CLASS_A->COMMON",1,"convertible at holder option into one share of Common; auto-converts on sale/transfer outside permitted events","A and Common share equally in dividends; Common elects 25% of board","K","A->Common documented")},
"0001090425": {"CLASS_A": ("L","LAMR",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","LAMR","CLASS_B->CLASS_A",1,"auto-converts into A on sale/transfer to non-permitted transferees","A and B equal in all respects except B has 10 votes","K","B->A documented")},
"0001694028": {"CLASS_A": ("L","LBRT",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"0 shares outstanding — all Class B redeemed/exchanged in Jan-2023 merger","K","dead class")},
"0000920760": {"CLASS_A": ("L","LEN",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("L","LEN.B",None,None,None,"Class B common registered 12(b), NYSE","W","listed (no price feed)")},
"0002052568": {"CLASS_A": ("L","LGN",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","LGN","CLASS_B->CLASS_A",1,"Up-C: LGN B Units + equal number of Class B shares exchange for Class A one-for-one (Exchange Agreement)","B carries voting; economics via paired LGN B Units","K","Up-C exchange documented")},
"0001141391": {"CLASS_A": ("L","MA",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","MA","CLASS_B->CLASS_A",1,"convertible into Class A one-for-one basis; conversion required before sale/transfer","B not publicly traded; equal economics","K","B->A documented")},
"0001326801": {"CLASS_A": ("L","META",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","META","CLASS_B->CLASS_A",1,"convertible into equivalent number of A; auto-converts on transfer","identical liquidation and dividend rights except voting","K","B->A documented")},
"0000063754": {"COMMON": ("L","MKC",None,None,None,"Common Stock Non-Voting registered 12(b), NYSE","W","listed non-voting common; voting/nonvoting members conflate under COMMON — R8-inventory concern")},
"0000072573": {"COMMON": ("L","MOV",None,None,None,"Common Stock registered 12(b), NYSE","W","listed common"),
               "CLASS_A": ("C","MOV","CLASS_A->COMMON",1,"convertible into Common at holder option at any time; auto-converts on transfer to non-permitted transferees","same market value per filing; equal economics","K","A->Common documented")},
"0001952073": {"CLASS_A": ("L","MSGE",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"unlisted 10-vote Dolan-family class under Stockholders Agreement; no conversion documented","K","no documented equivalence")},
"0001050446": {"CLASS_A": ("L","MSTR",None,None,None,"Class A common registered 12(b), Nasdaq (MSTR; STRC/STRF/STRK/STRD are preferred, not member classes)","W","listed"),
               "CLASS_B": ("C","MSTR","CLASS_B->CLASS_A",1,"convertible at any time at holder option into one share of Class A","same rights except 10 vs 1 votes","K","B->A documented")},
"0001477333": {"CLASS_A": ("L","NET",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","NET","CLASS_B->CLASS_A",1,"convertible into equivalent number of A; converts on cessation of employment/transfer with limited exceptions","B not listed; dividends as declared","K","B->A documented")},
"0000320187": {"CLASS_B": ("L","NKE",None,None,None,"Class B common registered 12(b), NYSE","W","listed"),
               "CLASS_A": ("C","NKE","CLASS_A->CLASS_B",1,"convertible upon request of the holder into one share of Class B","A not publicly traded; equal economics","K","A->B documented")},
"0002063196": {"CLASS_A": ("L","NTSK",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","NTSK","CLASS_B->CLASS_A",1,"convertible at any time at holder option into one share of A; auto-converts on sale/transfer except permitted transfers","identical rights except voting/conversion/transfer; B has 20 votes","K","B->A documented")},
"0001691493": {"CLASS_A": ("L","NU",None,None,None,"Class A ordinary registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","NU","CLASS_B->CLASS_A",1,"convertible at holder option into one Class A; auto-converts at election of majority of B holders","identical rights except 20-vs-1 votes","W","B->A documented")},
"0000071691": {"CLASS_A": ("L","NYT",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","NYT","CLASS_B->CLASS_A",1,"convertible at holder's option on a share-for-share basis into Class A","equal participation in liquidation and dividends","K","B->A documented")},
"0001660134": {"CLASS_A": ("L","OKTA",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","OKTA","CLASS_B->CLASS_A",1,"convertible into A at holder option one-for-one; auto-converts on sale/transfer with limited exceptions","identical rights except voting/conversion","K","B->A documented")},
"0001568651": {"CLASS_A": ("L","OSCR",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","OSCR","CLASS_B->CLASS_A",1,"auto-converts one-for-one into A on 2028-03-02 or earlier per Amended Charter","identical rights except voting/conversion","K","B->A documented")},
"0001943896": {"CLASS_A": ("L","RBRK",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","RBRK","CLASS_B->CLASS_A",1,"convertible at holder option into one share of A; auto-converts one-to-one on sale/transfer except permitted transfers","liquidation and dividend rights identical except voting/conversion/transfer","K","B->A documented")},
"0000872589": {"COMMON": ("L","REGN",None,None,None,"Common Stock registered 12(b), Nasdaq","W","listed common"),
               "CLASS_A": ("C","REGN","CLASS_A->COMMON",1,"convertible at any time at holder option into Common on a share-for-share basis","Class A is a convertible class; equal economics","K","A->Common documented")},
"0001037038": {"CLASS_A": ("L","RL",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","RL","CLASS_B->CLASS_A",1,"convertible immediately into Class A on a one-for-one basis by the holder","substantially identical rights except voting","K","B->A documented")},
"0001583708": {"CLASS_A": ("L","S",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","S","CLASS_B->CLASS_A",1,"auto-converts to A on earliest of 66-2/3% B-holder vote, 7yrs post-prospectus, or transfer with exceptions","identical rights except voting/conversion/transfer","K","B->A documented")},
"0000949870": {"CLASS_A": ("L","SAM",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","SAM","CLASS_B->CLASS_A",1,"freely convertible into one share of A upon request of any B holder","participates equally in dividends and earnings","K","B->A documented")},
"0001697500": {"CLASS_A": ("L","SEI",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","SEI","CLASS_B->CLASS_A",1,"conversion of Class B for an equal amount of Class A","equal amount of Class A per share","K","B->A documented")},
"0000088948": {"CLASS_A": ("L","SENEA",None,None,None,"Common Stock Class A registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("L","SENEB",None,None,None,"Common Stock Class B registered 12(b), Nasdaq","W","listed (no price feed)")},
"0001594805": {"CLASS_A": ("L","SHOP",None,None,None,"Class A Subordinate Voting registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","SHOP","CLASS_B->CLASS_A",1,"convertible into Class A subordinate voting at holder option; auto-converts in certain circumstances","equal participation/dividend rights; 10 votes","K","B->A documented")},
"0001063761": {"CLASS_A": ("L","SPG",None,None,None,"Common stock registered 12(b), NYSE","W","listed common"),
               "CLASS_B": ("C","SPG","CLASS_B->CLASS_A",1,"converts automatically into equal number of shares of common on certain events; convertible at holder option","equal economics to common","K","B->Common documented")},
"0001795250": {"CLASS_A": ("L","SPHR",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"unlisted Dolan-family class; no conversion/equivalence documented in reviewed filings","K","no documented equivalence")},
"0001973266": {"CLASS_A": ("L","TKO",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Class B explicitly 'does not have economic rights' — no dividends; pure voting instrument","K","documented no economic rights")},
"0000024545": {"CLASS_A": ("L","TAP.A",None,None,None,"Class A common registered 12(b), NYSE","W","listed (no price feed)"),
               "CLASS_B": ("L","TAP",None,None,None,"Class B common registered 12(b), NYSE","W","listed")},
"0001650372": {"CLASS_A": ("L","TEAM",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","TEAM","CLASS_B->CLASS_A",1,"auto-converts into one share of A on 66-2/3% consent, B<10% of combined, or non-permitted transfer","equal per-share distribution rights","K","B->A documented")},
"0001717115": {"CLASS_A": ("L","TEM",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","TEM","CLASS_B->CLASS_A",1,"convertible at any time at holder option into one share of A","identical rights except voting","K","B->A documented")},
"0001880661": {"CLASS_A": ("L","TPG",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"Class B entitles holder to 'identical NON-economic rights' only — voting class, economics via OpCo units","K","documented non-economic class"),
               "COMMON": ("C","TPG","COMMON->CLASS_A",1,"nonvoting Class A convertible into voting Class A upon transfer to a third party per Investor Rights Agreement","identical in all respects except no voting rights","K","nonvoting-A -> A documented")},
"0000100493": {"CLASS_A": ("L","TSN",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","TSN","CLASS_B->CLASS_A",1,"convertible into Class A on a share-for-share basis","participating convertible; market value = Class A price per filing","K","B->A documented")},
"0000352915": {"CLASS_B": ("L","UHS",None,None,None,"Class B common registered 12(b), NYSE","W","listed"),
               "CLASS_A": ("C","UHS","CLASS_A->CLASS_B",1,"convertible share-for-share into Class B","not traded; filing states same market value as B","K","A->B documented"),
               "CLASS_C": ("C","UHS","CLASS_C->CLASS_B",1,"convertible share-for-share into Class B","not traded; filing states same market value as B","K","C->B documented"),
               "CLASS_D": ("C","UHS","CLASS_D->CLASS_B",1,"convertible share-for-share into Class B","not traded; filing states same market value as B","K","D->B documented")},
"0000717954": {"CLASS_A": ("L","UNF",None,None,None,"Common Stock registered 12(b), NYSE","W","listed common"),
               "CLASS_B": ("C","UNF","CLASS_B->CLASS_A",1,"convertible to Common Stock share-for-share; not freely transferable except on conversion","10 votes; equal economics on conversion","K","B->Common documented")},
"0001090727": {"CLASS_B": ("L","UPS",None,None,None,"Class B common registered 12(b), NYSE","W","listed"),
               "CLASS_A": ("C","UPS","CLASS_A->CLASS_B",1,"each share of class A convertible into one share of class B","equal per-share distributions legally entitled","K","A->B documented")},
"0001403161": {"CLASS_A": ("L","V",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B1": ("N",None,None,None,None,"12(g) class; conversion rate into A is formula-variable (VE-litigation escrow adjustment) — no fixed ratio documentable","K","formula-variable rate"),
               "CLASS_B2": ("N",None,None,None,None,"12(g) class; conversion rate into A is formula-variable — no fixed ratio documentable","K","formula-variable rate"),
               "CLASS_B3": ("N",None,None,None,None,"12(g) class; conversion rate into A is formula-variable — no fixed ratio documentable","K","formula-variable rate"),
               "CLASS_C": ("N",None,None,None,None,"12(g) class; conversion to A at adjustable rate tied to covered-litigation recovery — no fixed ratio documentable","K","formula-variable rate"),
               "COMBINED:B1+B2+B3": ("N",None,None,None,None,"combined member — decomposed into B-1/B-2/B-3 constituents to avoid double count; constituents nonbinding","K","combined member — excluded")},
"0001592386": {"CLASS_A": ("L","VIRT",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","VIRT","CLASS_B->CLASS_A",1,"convertible into Class A on a one-for-one basis","Up-C: economics via paired Virtu Financial Units","K","B->A documented"),
               "CLASS_C": ("N",None,None,None,None,"Class C/D explicitly 'do not have any of the economic rights (including dividends and liquidation distributions)'","K","documented no economic rights"),
               "CLASS_D": ("N",None,None,None,None,"Class C/D explicitly 'do not have any of the economic rights'","K","documented no economic rights")},
"0002064947": {"CLASS_A": ("L","WBI",None,None,None,"Class A shares (LLC interests) registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","WBI","CLASS_B->CLASS_A",1,"Up-C: OpCo Units + surrendered Class B shares exchange for Class A one-for-one or equivalent cash","B not listed; economics via paired OpCo Units","K","Up-C exchange documented")},
"0001445305": {"CLASS_A": ("L","WK",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","WK","CLASS_B->CLASS_A",1,"convertible into one share of A at any time; auto-converts on certain transfers/events","identical rights except voting","K","B->A documented")},
"0001826470": {"CLASS_A": ("L","WOOF",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("N",None,None,None,None,"two distinct subclasses (B-1 nonvoting + B-2 voting) conflate under one member label; B-1 converts only with paired B-2 surrender — no single-class binding provable","K","member conflation; no provable binding")},
"0000105016": {"COMMON": ("L","WSO",None,None,None,"Common stock registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("L","WSOB",None,None,None,"Class B common registered 12(b), NYSE","W","listed (no price feed)")},
"0000795403": {"CLASS_A": ("L","WTS",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","WTS","CLASS_B->CLASS_A",1,"convertible into one share of A (10-vote B to 1-vote A)","equal dividend and liquidation rights","K","B->A documented")},
"0001512673": {"CLASS_A": ("L","XYZ",None,None,None,"Class A common registered 12(b), NYSE","W","listed"),
               "CLASS_B": ("C","XYZ","CLASS_B->CLASS_A",1,"convertible into equivalent number of A; auto-converts on transfer and when B<5% of combined voting power","identical liquidation and dividend rights except voting","K","B->A documented")},
"0001617640": {"CLASS_A": ("L","ZG",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","ZG","CLASS_B->CLASS_A",1,"convertible into one share of A at holder option; auto-converts on majority-vote of B holders","equal dividend and liquidation rights across classes","A","B->A documented; re-cited to FY2015 10-K accn 0001193125-16-461241 — shareholders'-equity note states verbatim 'each share of Class B common stock, at the option of the holder, may be converted into one share of Class A common stock, or automatically converted into Class A common stock upon the affirmative vote ... of a majority of the shares of the Class B common stock' (Challenger B-3 fix; prior 10-K accn 0001617640-26-000015 contained no class-conversion prose)"),
               "CLASS_C": ("L","Z",None,None,None,"Class C capital stock registered 12(b), Nasdaq","W","listed")},
"0001585521": {"CLASS_A": ("L","ZM",None,None,None,"Class A common registered 12(b), Nasdaq","W","listed"),
               "CLASS_B": ("C","ZM","CLASS_B->CLASS_A",1,"auto-converts into one share of A on transfer (except permitted), holder death/incapacity, or board-specified date","same dividend and liquidation rights","K","B->A documented")},
"0001883685_": {},
"0001468174x": {},
}
del T["0001883685_"]; del T["0001468174x"]
# fmt: on


DOCS = r"C:\Users\user\AppData\Local\Temp\p39\docs"
PACKETS = r"data\output\p39_review_packets.json"

# Alt-document citations (re-cited filings outside the winning/10-K
# pair). Zillow: Challenger B-3 — the cited 10-K/10-Q contain no
# class-conversion prose; the FY2015 10-K does (verified verbatim).
ALT_DOCS = {
    "0001617640": {
        "accn": "0001193125-16-461241", "form": "10-K",
        "filed": "2016-02-12", "doc": "d78539d10k.htm",
        "fetched_sha":
            "4050c87c27daaf82aaedaa0696d2c73c1b98f4d05d0cc938d191acd6d6a7e092",
        "bytes": 1351204,
        "accepted": "2016-02-12T14:01:57.000Z",
    },
    # P39-T2-F2: AZN symbol-bearing re-citation — 6-K press release
    # "AstraZeneca begins trading on NYSE" (2026-02-02): ordinary
    # shares 'will continue to trade under the ticker symbol "AZN"'.
    "0000901832": {
        "accn": "0001654954-26-000792", "form": "6-K",
        "filed": "2026-02-02", "doc": "a2714r.htm",
        "fetched_sha":
            "e609341048a80d056c340124d935dc8e5010faa72f24435e4e7afeb4f809daab",
        "bytes": 22027,
        "accepted": "2026-02-02T12:25:40.000Z",
    },
}

# P39-T2-F2 addendum — replacement rows mint NEW binding_ids
# (registry is append-only) and carry a ``supersedes`` edge to the
# adjudicated-away row, which stays in the registry untouched.
F2 = {
    ("0000901832", "ORDINARY"): {
        "bid": "P39F2-0000901832-ORDINARY",
        "supersedes": "P39S1-0000901832-ORDINARY",
        "section": "6-K press release — NYSE direct listing "
                   "announcement (ticker symbol statement)",
    },
    ("0001468174", "CLASS_B"): {
        "bid": "P39F2-0001468174-CLASS_B",
        "supersedes": "P39S1-0001468174-CLASS_B",
    },
}
F2_SOURCE = "P39-T2-F2-seed"


def _ts(s):
    import pandas as pd
    return pd.Timestamp(s)


def _cache_file(accn: str, doc: str) -> str:
    return os.path.join(DOCS, f"{accn.replace('-', '')}_{doc}")


def _plain(raw: bytes) -> str:
    t = raw.decode("utf-8", errors="replace")
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    return re.sub(r"\s+", " ", t)


_CLASS_RE = re.compile(r"^CLASS_([A-Z])(\d*)$")


def _class_pat(label: str):
    m = _CLASS_RE.match(label)
    if m:
        letter, num = m.group(1), m.group(2)
        if num:
            return re.compile(
                rf"(?:class|series)\s+{letter}\s*[-–]?\s*{num}\b"
                rf"|(?:class|series)\s+{letter}\b", re.I)
        return re.compile(rf"(?:class|series)\s+{letter}\b", re.I)
    if label == "COMMON":
        # bare "common stock/shares" (not "Class X common stock"),
        # plus nonvoting-class phrasing (e.g. TPG nonvoting Class A)
        return re.compile(
            r"(?:(?<!class\s)(?<!class\s\w\s)common\s+(?:stock|shares))"
            r"|nonvoting", re.I)
    if label == "ORDINARY":
        return re.compile(r"ordinary shares?", re.I)
    if label.startswith("COMBINED:"):
        return re.compile(r"(?:class|series)\s+b\b", re.I)
    return None


_TRIG = re.compile(
    r"(?i)\bconvert\w*\b|\bexchangeable\b|\bexchange[sd]?\s+(?:for|into)\b"
    r"|\bredeemable\b|\bredeem(?:ed|s|ing)?\s+(?:for|into)\b")
_NEG = re.compile(
    r"(?i)senior notes?|convertible (?:senior )?notes?|indenture"
    r"|equity awards?|restricted (?:stock|share) units?|\brsus?\b"
    r"|share units|stock options?|treasury stock method"
    r"|as[- ]?if converted|if-converted|merger consideration"
    r"|purchase price|warrants?|derivatives?|incentive plans?"
    r"|compensation plans?|notes? due|equity method")
_RATIO = re.compile(
    r"(?i)one[- ]?for[- ]?one|share[- ]?for[- ]?share|equal number"
    r"|into one share|at the rate|2,?400|per share|one-to-one")
_OPT = re.compile(
    r"(?i)option of the|holder'?s option|at any time"
    r"|automatically convert|upon (?:its |a )?transfer|written consent"
    r"|right to (?:convert|exchange)")
_PAIR = re.compile(
    r"(?i)corresponding|paired|together with|along with"
    r"|a corresponding number|one-for-one|equal number")


def _sentence_span(t: str, pos: int, lim: int = 420):
    """Expand ``pos`` to the enclosing sentence (. ! ? or newline-ish
    boundaries), capped at ±lim chars."""
    lo = max(0, pos - lim)
    hi = min(len(t), pos + lim)
    i = t.rfind(". ", lo, pos)
    if i > 0:
        lo = i + 2
    j = t.find(". ", pos, hi)
    if j > 0:
        hi = j + 1
    return t[lo:hi]


def _text_passage(raw: bytes, label: str, direction: str | None):
    """Locate the class-conversion/exchange clause in the document
    text; return a verbatim excerpt or None. Positive evidence is
    scored on the trigger sentence + ±250-char context (sentence
    co-occurrence of source class, target class and ratio terms
    dominates); debt/compensation-plan terms only penalize when they
    appear inside the trigger's own sentence."""
    cp = _class_pat(label)
    if cp is None:
        return None
    t = _plain(raw)
    tgt_pat = None
    if direction and "->" in direction:
        tgt_pat = _class_pat(direction.split("->", 1)[1])
    best_key, best_m = (-99, 10 ** 9), None
    for m in _TRIG.finditer(t):
        w_s = max(0, m.start() - 250)
        w = t[w_s: m.end() + 250]
        sent = _sentence_span(t, m.start())
        s = 0
        if cp.search(w):
            s += 2
        if cp.search(sent):
            s += 2
        if tgt_pat is not None:
            if tgt_pat.search(w):
                s += 1
            if tgt_pat.search(sent):
                s += 1
        if _RATIO.search(w):
            s += 1
        if _RATIO.search(sent):
            s += 1
        if _OPT.search(sent):
            s += 1
        if (cp.search(sent) and tgt_pat is not None
                and tgt_pat.search(sent)
                and (_RATIO.search(sent) or _OPT.search(sent))):
            s += 2
        if _PAIR.search(sent):
            s += 2
        neg = len(_NEG.findall(sent))
        s -= 4 * min(neg, 3)
        dist = min((abs(cm.start() - (m.start() - w_s))
                    for cm in cp.finditer(w)), default=10 ** 9)
        if (s, -dist) > best_key:
            best_key, best_m = (s, -dist), m
    if best_m is None or best_key[0] < 6:
        return None
    seg = t[max(0, best_m.start() - 340): best_m.end() + 340].strip()
    if best_m.start() - 340 > 0:
        i = seg.find(" ")
        seg = ("... " + (seg[i + 1:] if i > 0 else seg))
    if best_m.end() + 340 < len(t):
        i = seg.rfind(" ")
        seg = (seg[:i] if i > 0 else seg) + " ..."
    return seg[:760]


def _cover_passage(raw: bytes, target: str | None):
    """Fallback: locate the Section-12(b) cover table in the document
    text and return the portion naming the target ticker."""
    if not target or not raw:
        return None
    t = _plain(raw)
    anchor = re.search(
        r"(?i)title of each (?:class|security)|trading symbol\(s\)"
        r"|securities registered pursuant to section 12\(b\)", t)
    sym = re.escape(target).replace(r"\-", r"[.\- ]")
    seg = t[anchor.start(): anchor.start() + 4000] if anchor else t
    m = re.search(sym, seg, re.I)
    if m is None:
        return None
    lo = max(anchor.start() if anchor else 0,
             (anchor.start() if anchor else 0) + m.start() - 380)
    hi = min(len(t), (anchor.start() if anchor else 0) + m.start() + 380)
    out = t[lo:hi].strip()
    return ("... " + out + " ...")[:700]


def _listing_passage(rec, accn, label, target, single_class):
    """Compose the Section-12(b) cover-page evidence (verbatim dei
    facts) for a LISTED_TICKER binding."""
    ents = (rec.get("listing") or {}).get(accn) or []
    want = ("Security12bTitle", "TradingSymbol", "SecurityExchangeName")
    dim_got: dict = {}
    und_sym = None
    for e in ents:
        if e["concept"] == "TradingSymbol" and not e["dims"]:
            txt = e["text"].strip().upper().replace(".", "-")
            if target and txt == target.upper().replace(".", "-"):
                und_sym = e["text"]
    accept_undim = bool(und_sym) or single_class
    und_got: dict = {}
    for e in ents:
        if e["concept"] not in want:
            continue
        cids = [d.get("class_id") for d in e["dims"]]
        if label in cids:
            dim_got.setdefault(e["concept"], e["text"])
        elif not cids and accept_undim:
            und_got.setdefault(e["concept"], e["text"])
    got = dim_got or und_got
    if got.get("TradingSymbol") or got.get("Security12bTitle"):
        return " ; ".join(
            f"{k}: \"{got[k]}\"" for k in want if got.get(k))
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--manifest", default=MANI)
    ap.add_argument("--evidence", default=EVID)
    ap.add_argument("--acceptance", default=ACCP)
    ap.add_argument("--classes", default=CLSS)
    ap.add_argument("--json-out", default=OUT_J)
    ap.add_argument("--md-out", default=OUT_M)
    ap.add_argument("--packets-out", default=PACKETS)
    ap.add_argument("--emit-only", action="store_true",
                    help="only regenerate artifacts, no DB writes")
    args = ap.parse_args()

    ev = json.load(open(args.evidence))
    acc = json.load(open(args.acceptance))
    cls = json.load(open(args.classes))
    man = json.load(open(args.manifest))
    mi = {i["ticker"]: i for i in man["inputs"]}
    frozen = sorted(t for t in cls if t not in RECOVERED)
    assert len(frozen) == 91, f"expected 91, got {len(frozen)}"
    run_stamp = datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    def doc_meta(cik, which):
        """(accn, sha256, effective_from, accepted_at, doc, form)."""
        rec = ev[cik]
        if which == "W":
            m = mi[rec["tickers"][0]]
            return (m["accession_number"], rec["winning"]["fetched_sha"],
                    str(m["filing_date"]) + "T00:00:00Z",
                    m["acceptance_datetime"], rec["winning"]["doc"],
                    rec["winning"]["form"])
        if which == "K":
            d = rec["k10"]
            if isinstance(d, dict):
                accd = (acc.get(cik) or {}).get(
                    d["accn"], {}).get("accepted")
                if not accd:
                    accd = str(d["filed"]) + "T23:59:59Z"
                return (d["accn"], d["fetched_sha"],
                        str(d["filed"]) + "T00:00:00Z", accd,
                        d["doc"], d["form"])
            # k10 == 'same-as-winning': the latest pre-cutoff 10-K IS
            # the winning doc (Challenger A-1 fix — previously emitted
            # a zero-row "evidence doc unavailable" pending verdict).
            m = mi[rec["tickers"][0]]
            return (m["accession_number"], rec["winning"]["fetched_sha"],
                    str(m["filing_date"]) + "T00:00:00Z",
                    m["acceptance_datetime"], rec["winning"]["doc"],
                    rec["winning"]["form"])
        if which == "A":
            d = ALT_DOCS.get(cik) or rec.get("alt")
            if not isinstance(d, dict):
                return None
            return (d["accn"], d["fetched_sha"],
                    str(d["filed"]) + "T00:00:00Z", d["accepted"],
                    d["doc"], d["form"])
        return None

    bindings_d: dict = {}
    reviews_d: dict = {}
    verdicts = []
    packets = []
    no_passage = []
    for tick in frozen:
        cik = cls[tick]["cik"]
        cdec = T.get(cik, {})
        tv = []
        full = True
        for lab in cls[tick]["elig"]:
            row = cdec.get(lab)
            if row is None:
                tv.append({"label": lab, "binding_type": "UNLISTED_NONBINDING",
                           "target": None, "citation": None,
                           "review_state": "UNRESOLVED_EVIDENCE",
                           "note": "no adjudication — fail closed"})
                full = False
                continue
            kind, target, direc, ratio, restr, rights, which, note = row
            meta = doc_meta(cik, which)
            if meta is None:
                tv.append({"label": lab, "binding_type": "UNLISTED_NONBINDING",
                           "target": None, "citation": None,
                           "review_state": "UNRESOLVED_EVIDENCE",
                           "note": "evidence doc unavailable"})
                full = False
                continue
            accn, sha, eff, accd, docname, form = meta
            f2 = F2.get((cik, lab))
            bid = f2["bid"] if f2 else f"P39S1-{cik}-{lab}"
            sec = (f2.get("section") if f2 else None) or (
                COVER if kind == "L" else EQNOTE)
            btype = {"L": "LISTED_TICKER", "C": "CONVERTIBLE_EQUIVALENT",
                     "E": "UNLISTED_EQUIVALENT", "N": "UNLISTED_NONBINDING",
                     "U": "UNLISTED_NONBINDING"}[kind]
            cite = {"accn": accn, "section": sec, "sha256": sha}
            bindings_d.setdefault(bid, {
                "binding_id": bid, "cik": cik, "class_label": lab,
                "binding_type": btype, "target_ticker": target,
                "conversion_direction": direc,
                "conversion_ratio": ratio,
                "conversion_restrictions": restr,
                "economic_rights": rights,
                "evidence_accn": accn, "evidence_section": sec,
                "evidence_sha256": sha,
                "effective_from": _ts(eff),
                "evidence_accepted_at": _ts(accd),
                "supersedes": f2.get("supersedes") if f2 else None,
                "source": F2_SOURCE if f2 else SRC,
            })
            passage = None
            if btype in AUTHORIZING:
                # extract the actual supporting text from the cached
                # EDGAR doc for the certifier's packet (R-P39-1)
                cp = _cache_file(accn, docname)
                raw = (open(cp, "rb").read()
                       if os.path.exists(cp) else b"")
                if kind == "L":
                    passage = _listing_passage(
                        ev[cik], accn, lab, target,
                        len(cls[tick]["elig"]) == 1)
                    if passage is None:
                        passage = _cover_passage(raw, target)
                if passage is None and raw:
                    passage = _text_passage(raw, lab, direc)
                if passage is None:
                    no_passage.append(bid)
                if bid not in {p["binding_id"] for p in packets}:
                    packets.append({
                        "binding_id": bid, "cik": cik,
                        "ticker": tick,
                        "tickers": list(ev[cik]["tickers"]),
                        "class_label": lab, "binding_type": btype,
                        "target_ticker": target,
                        "conversion": {
                            "direction": direc, "ratio": ratio,
                            "restrictions": restr},
                        "economic_rights": rights,
                        "evidence": {
                            "accn": accn, "section": sec,
                            "sha256": sha, "accepted_at": accd,
                            "form": form, "doc": docname},
                        "effective_from": eff,
                        "quoted_passage": passage,
                        "research_note": note,
                        "certification_state": "PENDING_CERTIFICATION",
                    })
            elif kind == "N":
                # informational review ONLY (documented call, R-P39-1
                # scope): non-authorizing type — cannot enable a
                # valuation leg; review_at = true write time so the row
                # is unapproved at the frozen-baseline cutoff.
                reviews_d.setdefault(f"P39R1-{bid}", {
                    "review_id": f"P39R1-{bid}",
                    "subject_type": "BINDING", "binding_id": bid,
                    "reviewer": REV,
                    "evidence_inspected": json.dumps(
                        {"accn": accn, "section": sec, "sha256": sha,
                         "note": note, "informational": True},
                        sort_keys=True),
                    "decision": "APPROVED",
                    "rationale":
                        "INFORMATIONAL research adjudication — "
                        "UNLISTED_NONBINDING is a non-authorizing "
                        "binding type; this approval can only record "
                        "the documented exclusion (fail-closed "
                        "direction, never enables a valuation leg). "
                        "review_at = true write time (post-cutoff): "
                        "invisible at the 2026-10-30T20:00Z frozen "
                        "baseline pending independent certification. "
                        + note,
                    "review_at": _ts(run_stamp),
                })
            state = {"L": "PENDING_CERTIFICATION",
                     "C": "PENDING_CERTIFICATION",
                     "E": "PENDING_CERTIFICATION",
                     "N": "NONBINDING_INFO_ADJUDICATED",
                     "U": "UNRESOLVED_EVIDENCE"}[kind]
            crow = {"label": lab, "binding_type": btype, "target": target,
                    "citation": cite, "review_state": state,
                    "note": note}
            if passage:
                crow["quoted_passage"] = passage
            tv.append(crow)
            if btype == "UNLISTED_NONBINDING" or kind == "U":
                full = False
        verdicts.append({"ticker": tick, "cik": cik, "classes": tv,
                         "verdict": "BINDING_COMPLETE" if full
                         else "BINDING_INCOMPLETE"})

    bindings = list(bindings_d.values())
    reviews = list(reviews_d.values())
    packets.sort(key=lambda p: p["binding_id"])
    written = {"bindings": 0, "reviews": 0, "skipped_b": 0, "skipped_r": 0}
    if not args.emit_only:
        con = duckdb.connect(args.db)
        exist_b = {r[0] for r in con.execute(
            "SELECT binding_id FROM class_bindings").fetchall()}
        exist_r = {r[0] for r in con.execute(
            "SELECT review_id FROM binding_reviews").fetchall()}
        newb = [b for b in bindings if b["binding_id"] not in exist_b]
        newr = [r for r in reviews if r["review_id"] not in exist_r]
        written["skipped_b"] = len(bindings) - len(newb)
        written["skipped_r"] = len(reviews) - len(newr)
        n_b = insert_class_bindings(con, newb)
        n_r = insert_binding_reviews(con, newr)
        written["bindings"] = n_b
        written["reviews"] = n_r
        con.close()

    n_auth = sum(1 for b in bindings
                 if b["binding_type"] in AUTHORIZING)
    assert len(packets) == n_auth, (
        f"packet coverage {len(packets)} != authorizing {n_auth}")
    summary = {"tickers": len(verdicts),
               "bindings_rows": len(bindings),
               "authorizing_bindings": n_auth,
               "review_packets": len(packets),
               "packets_missing_passage": sorted(no_passage),
               "reviews_rows": len(reviews),
               "reviews_policy":
                   "R-P39-1: ZERO APPROVED reviews for "
                   "valuation-authorizing bindings (pending "
                   "P39-T2-CERT). Informational APPROVED reviews "
                   "retained for UNLISTED_NONBINDING rows only "
                   "(non-authorizing; review_at=true write time, "
                   "post-cutoff). UNRESOLVED rows carry no review.",
               "inserted": written,
               "counts": {}}
    for v in verdicts:
        for c in v["classes"]:
            k = c["binding_type"]
            summary["counts"][k] = summary["counts"].get(k, 0) + 1
    out = {"artifact": "p39_seed_verdicts", "summary": summary,
           "verdicts": verdicts}
    Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(args.json_out, "w"), indent=1)

    Path(args.packets_out).parent.mkdir(parents=True, exist_ok=True)
    json.dump({"artifact": "p39_review_packets",
               "policy": summary["reviews_policy"],
               "convention": {
                   "certifier": "P39-T2-CERT independent reviewer",
                   "review_at": "2026-10-30T20:00Z cutoff instant "
                                "(R-P39-2 retroactive certification; "
                                "rationale must document it)",
                   "created_at": "true write time"},
               "packets": packets},
              open(args.packets_out, "w"), indent=1)

    lines = [
        "# P3.9 seed verdicts — frozen 91-ticker population (P39-T2 + F1 + F2)",
        "",
        "P39-T2-F1 rework per orchestrator rulings R-P39-1/2/3:",
        "- **No self-approval (R-P39-1):** ZERO `binding_reviews` rows "
        "are written for valuation-authorizing bindings "
        "(LISTED_TICKER / CONVERTIBLE_EQUIVALENT / "
        "UNLISTED_EQUIVALENT). All authorizing rows are PENDING "
        "certification; per-binding review packets are emitted to "
        "`data/output/p39_review_packets.json` (evidence + quoted "
        "passage) for the independent certifier (P39-T2-CERT), which "
        "writes APPROVED reviews at review_at = 2026-10-30T20:00Z "
        "(R-P39-2 retroactive-certification convention).",
        "- **NONBINDING rows** keep an informational APPROVED review "
        "(reviewer 'executor-B research', review_at = true write "
        "time — post-cutoff, hence invisible at the frozen baseline). "
        "The type is non-authorizing so the review can never enable a "
        "valuation leg; it only records the research adjudication "
        "(documented call under the ruling's 'informational or none' "
        "latitude). UNRESOLVED classes carry no review.",
        "- **Zillow CLASS_B re-cited (R-P39-3):** accn "
        "0001193125-16-461241 (FY2015 10-K) — shareholders'-equity "
        "note contains the B→A conversion clause verbatim; the prior "
        "10-K citation (0001617640-26-000015) contained no "
        "class-conversion prose.",
        "- **Advisory fixes:** BRK CLASS_B target corrected to "
        "`BRK-B` (market_prices feed convention; cover TradingSymbol "
        "is 'BRK.B'); EL/FLWS/MSGE/TEAM/UNF CLASS_B now get explicit "
        "binding rows — their latest 10-K IS the winning doc "
        "(k10='same-as-winning' fallback, previously emitted as "
        "zero-row pending verdicts).",
        "- **P39-T2-F2 addendum:** AZN ORDINARY re-cited to the "
        "2026-02-02 direct-listing 6-K (accn 0001654954-26-000792 — "
        "ordinary shares trade on NYSE under ticker symbol \"AZN\" "
        "verbatim); new binding `P39F2-0000901832-ORDINARY` "
        "supersedes the CERT-rejected `P39S1-0000901832-ORDINARY` "
        "(blank TradingSymbol cell). H CLASS_B recovered as "
        "CONVERTIBLE_EQUIVALENT (10-K share-for-share B→A clause, "
        "P39-T2-CERT missed-candidate adjudication); new binding "
        "`P39F2-0001468174-CLASS_B` supersedes the prior NONBINDING "
        "row. Old rows stay in the registry (append-only).",
        "",
        f"Tickers: {summary['tickers']}  ·  binding rows: "
        f"{summary['bindings_rows']}  ·  authorizing: "
        f"{summary['authorizing_bindings']}  ·  review packets: "
        f"{summary['review_packets']}  ·  informational reviews: "
        f"{summary['reviews_rows']}  ·  inserted this run: "
        f"{written['bindings']} bindings / {written['reviews']} reviews",
        f"Counts: {summary['counts']}", "",
        "| ticker | cik | class | binding_type | target | review_state | note |",
        "|---|---|---|---|---|---|---|"]
    for v in verdicts:
        for c in v["classes"]:
            lines.append(
                f"| {v['ticker']} | {v['cik']} | {c['label']} | "
                f"{c['binding_type']} | {c['target'] or '—'} | "
                f"{c['review_state']} | {(c['note'] or '')[:110]} |")
        lines.append(f"| **{v['ticker']} verdict** | | | | | | "
                     f"**{v['verdict']}** |")
    Path(args.md_out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
