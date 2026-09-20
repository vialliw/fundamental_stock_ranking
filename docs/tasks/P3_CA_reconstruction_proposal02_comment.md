I’ve reviewed proposal v2 as an **architecture amendment**, not merely as an implementation detail. It is materially stronger than v1: the observability-based PIT argument is better, `market_prices` remains canonical/upsertable, event-level lineage is introduced, and validation is now stratified rather than relying on a universal tolerance. 

My status would be **HOLD — 4 MUST-FIX items, then likely approve**. I would not reopen the overall design again; these are gaps inside the proposed reconstruction contract.

1. **The factor-date boundary must be mathematically defined and tested.** The core reconstruction is currently stated as `norm_close(D) × Π factors after D`.  “After D” is not precise enough for corporate-action reconstruction. The architecture must state whether an event whose `ex_date == price_date` participates in the product. This is exactly where an off-by-one error can produce a huge false raw price around a 4:1 or 10:1 split.

   The contract should define something like:

   ```text
   reconstruction_factor(D)
       = product of applicable events E
         where E.ex_date > D
   ```

   **only if R0 proves that this is yfinance's transformation convention.** Do not assume `>` rather than `>=`; calibrate it.

   R0 therefore needs explicit boundary cases for every supported class:

   ```text
   D = ex_date - one trading session
   D = ex_date
   D = ex_date + one trading session
   ```

   and for multiple corporate events on one ticker. Until this is frozen, `reconstruction_factor` is not actually a deterministic contract.

2. **`canonical_event_class` needs an authoritative classification mechanism.** Section 7 says every provider event is classified A–E at ingestion and unsupported classes become `RECONSTRUCTION_UNAVAILABLE`, which is the right policy.  But the proposal never specifies **how** an event becomes A, B, C or D.

   This matters particularly because the yfinance field itself is effectively a factor stream; a value such as:

   ```text
   4.0
   0.125
   1.281
   1.253
   ```

   does not by itself provide enough semantic authority to say “ordinary split” versus “spin-off pseudo-factor.”

   I would require every event to have something like:

   ```text
   classification_source
   classification_method
   classification_version
   classification_evidence_ref
   classification_confidence/status
   ```

   and define the rule:

   ```text
   No authoritative classification
   => canonical_event_class = UNKNOWN/E
   => RECONSTRUCTION_UNAVAILABLE
   ```

   Do **not** classify from factor magnitude heuristics such as “integer = split” or “1.x = distribution.”

   This becomes especially important because the proposed initial whitelist is A/B/D.  Class D cannot be safely supported unless its classification is itself independently evidenced.

3. **§8.3 currently weakens the hard equivalence requirement in §4.** Section 4 states the correct hard gate:

   ```text
   reconstructed_close(D)
   ==
   independently observed raw_close(D)
   ```

   within a calibrated event-class tolerance. 

   But §8.3 later says an accepted class may have **either** independent corporate-action evidence **or** independent historical raw-close evidence.  Those are not equivalent forms of evidence.

   A split calendar can establish:

   ```text
   AAPL had a 4:1 split
   ```

   but it does not by itself establish:

   ```text
   reconstructed historical close = actual tape close
   ```

   Similarly, an 8-K describing a spin-off can establish what corporate action occurred without proving that yfinance's `1.281` pseudo-factor decodes its transformed Close exactly the way the reconstruction assumes.

   I recommend preserving the Section 4 gate as authoritative:

   ```text
   To approve a reconstruction algorithm/event class:
       independent raw-price observations are required
       on the stratified calibration set.

   Corporate-action evidence:
       verifies event identity/class/factor semantics,
       but is supplementary rather than a substitute
       for reconstructed-close equivalence.
   ```

   This does not mean every production price row needs a second provider lookup. It means **R0 calibration must prove the decoding algorithm against independent tape/raw-close observations for each supported class**, including event-boundary examples.

   I would therefore change the open-item proposal that “split calendar suffices for A/B.”  It suffices to establish the split event, not the entire raw-price decoding contract.

4. **The current lineage design is not fully forensic if provider corrections overwrite corporate-action events.** The proposal correctly recognizes that factor product/count is insufficient and adds `factor_set_hash` plus `market_corporate_actions`.  That's the right direction.

   But consider:

   ```text
   September:
       event factor = 1.281
       factor_set_hash = ABC

   October:
       provider corrects event factor = 1.279
       canonical corporate-action row is updated
       market_prices is reconstructed/upserted
   ```

   If `market_corporate_actions` retains only the newest event representation, what exact events does historical hash `ABC` refer to?

   A hash without the immutable data it hashes is not sufficient forensic lineage.

   I would therefore make one of these architectural choices explicit:

   ```text
   A. market_corporate_actions is append-only/vintage-aware
      with retrieval/version identity

   OR

   B. current canonical event table is upsertable,
      plus immutable market_corporate_action_history

   OR

   C. reconstruction audit record contains the complete
      canonical serialized factor-set snapshot
   ```

   Because of this, I lean toward making an immutable reconstruction/event audit facility **required rather than optional**. The optional `market_price_reconstruction_history` currently preserves price-reconstruction vintages, but the architecture also needs to guarantee preservation of the exact factor-set contents that produced each `factor_set_hash`. 

There are also three smaller points I would incorporate while making those fixes. Define exactly which historical price range becomes unavailable when an unsupported event is encountered—for an event at `E`, it will generally affect reconstructed observations whose decoding depends on that event, rather than necessarily invalidating the ticker's entire history. Specify canonical serialization for `factor_set_hash`—sorting, included fields, date representation, numeric representation and reconstruction version—so two implementations hash the same event set identically. And distinguish **historical-value PIT correctness** from **provider-vintage reproducibility**: the proposal's observability argument supports the former if reconstruction equals independently observed historical tape prices, but using later factor information does not mean the reconstruction algorithm itself would have been executable at date D from the provider information then available. That distinction should be stated explicitly. 

The broader architecture I **do support**. Reconstruction belongs inside the yfinance adapter rather than leaking provider quirks downstream.  `RECONSTRUCTION_UNAVAILABLE` is a very useful state and should absolutely remain distinct from `MISSING_PRICE`.  The stratified R0 calibration is also the right approach; freezing tolerances only after seeing event-class-specific reconstruction errors is much more defensible than imposing an arbitrary 0.5%. 

So my recommended architecture ruling is:

```text
Reopen architecture:          YES
Provider-side reconstruction: APPROVED IN PRINCIPLE
Canonical raw basis:          APPROVED
Two-layer persistence:        APPROVED
R0 stratified calibration:    APPROVED

Architecture v0.5 release:    HOLD
until MF1–MF4 above are incorporated
```

Once those four points are fixed, I think this contingency route is strong enough to proceed to **P3.1 v5 / R0 reconstruction validation** without another broad architectural redesign.
