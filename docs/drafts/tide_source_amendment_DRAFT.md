# DRAFT, not frozen: Tide source amendment (binds Tide v1 and the Tide v2 draft)

Status: draft of 3 December 2026 by the owning chat. It is to be completed with the field mapping below, hashed and
committed as `prereg/tide_source_amendment.md` **before any PTAB record is read**. No PTAB record has been read for
Tide as at this draft.

## Why

Tide v1 (`prereg/tide_prereg.md`, SHA-256 `23a74a67abf3eb42d0d393641ced5b1f9609b0113aad55ac8bd3b472a99a7bda`) names
its source as the USPTO Open Data Portal (ODP) PTAB trials API (`api.uspto.gov/api/v1/patent/trials/`), decisions and
proceedings. The operator cannot obtain an ODP API key. Since 18 June 2026 the ODP web portal requires a signed-in
USPTO.gov account (two-factor sign-in); with such an account, without ID.me, the portal's PTAB Decisions page can
download up to 3,000 records at a time (operator, 3 December 2026).

## Amendment

1. **Source.** The same ODP PTAB records, obtained by the portal's download from its PTAB pages while signed in,
   instead of through the API endpoint. Population, sample and holdout dates, counting rules 1 to 6, definitions,
   statistics, decision rule and limitations are unchanged, except as item 3 states.
2. **Completeness.** Downloads are made in date batches small enough to stay under the 3,000-record cap. For each
   batch the portal's reported number of results and the number of rows downloaded are recorded; they must agree, and
   a batch that does not agree is split and downloaded again. The reconciliation table is committed with the data.
   USPTO records are US government works and may be committed to the public repository.
3. **Field mapping (to be completed before hashing, from the export's header row only).** The frozen rules need
   these fields; the column that supplies each is entered here.

   Expected columns, from the public ODP field list (the API's decision record, which the portal's download serves);
   each is to be confirmed against the header before hashing:

   | Frozen rule | Field needed | Expected ODP field | Confirmed column |
   |---|---|---|---|
   | Arms 1 and 2 | Trial number; trial type (IPR, PGR, CBM) | `trialNumber`; `trialTypeCode` | to be entered |
   | Counting rule 1 | The record's own decision-type field | `decisionData.decisionTypeCategory` (not `trialOutcomeCategory`, which describes the trial, not the decision) | to be entered |
   | Counting rule 2 | Decision issue date | `decisionData.decisionIssueDate` | to be entered |
   | Counting rule 3, owner | Patent owner name and real parties in interest | `patentOwnerData.patentOwnerName`; `patentOwnerData.realPartyInInterestName` | to be entered |
   | Counting rule 3, petitioner | Petitioner name and real parties in interest | `regularPetitionerData.realPartyInInterestName` | to be entered |

   - **Petitioner name.** The ODP record has no separate petitioner-name field; the petitioner is identified by its
     real-party-in-interest field. That was already true of the API source Tide v1 named, so reading the petitioner
     side from that field is the frozen rule as the source allows, not a change; it is recorded here so it is not
     mistaken for one.
   - **Several names in one field.** A party field may hold several names. They are split on semicolons, vertical
     bars and line breaks, never on commas (company names contain commas), before Earth v1's matching is applied.
     Without this, the shared name normaliser would keep only the text before the first semicolon.
   - **Decision-type values.** Which values of the decision-type field count as a final written decision and as an
     institution decision is fixed in `KIND` in `scripts/tide_odp_convert.py` and stated here, from the header step's
     list of distinct values, before hashing. Every other value is excluded and counted.

   - If every field is present, the amendment is procedural only and Tide v1 runs as frozen.
   - If the decision-type field is absent, Tide cannot run on this source: the decision type must not be inferred
     from document titles or text after the records are read.
   - If real parties in interest are absent from the decisions download, the portal's proceedings (trials) download
     is used for them, joined on trial number, under the same completeness rule. If no download carries them, counting
     rule 3 is restated to the named petitioner and patent owner only, and this is recorded as a substantive change and
     a limitation (fewer matched parties; a subsidiary litigating in its own name is lost in Tide v1 and found only
     through tiers B1 and B2 in Tide v2).
4. **How the header is read.** The operator downloads one batch into `data/tide/raw/`. `scripts/tide_odp_convert.py --header` prints
   the column names and the distinct values of the decision-type and trial-type fields, and nothing else: no dates, no
   parties and no counts by date. No other row value is read until this amendment is hashed; the converter refuses to
   run until `prereg/tide_source_amendment.md` exists.

## Multiple testing (rule 4)

Tide adds **one** row to the BH family when it reports: Tide v1's PTAB final-written-decision arm, primary sample,
decided jointly with Tide v2 under the v2 draft's joint rule (one hypothesis, not two). The institution arm (secondary)
and the Earth arm (companion) add no rows. It is stated against the m recorded at the freeze: 113 after Moon-T's row (governance v1.55), so 114 unless another thread's row is entered first. Under Moon-T rule 15, Moon-T was not
supported, so Tide is tested at 0.05.
