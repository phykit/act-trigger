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

   | Frozen rule | Field needed | Export column |
   |---|---|---|
   | Arms 1 and 2 | Trial number and trial type (IPR, PGR, CBM) | to be entered |
   | Counting rule 1 | The record's own decision-type field (final written decision; institution granted or denied) | to be entered |
   | Counting rule 2 | Decision issue date | to be entered |
   | Counting rule 3 | Patent owner name and the patent owner's real parties in interest | to be entered |
   | Counting rule 3 | Petitioner name and the petitioner's real parties in interest | to be entered |

   - If every field is present, the amendment is procedural only and Tide v1 runs as frozen.
   - If the decision-type field is absent, Tide cannot run on this source: the decision type must not be inferred
     from document titles or text after the records are read.
   - If real parties in interest are absent from the decisions download, the portal's proceedings (trials) download
     is used for them, joined on trial number, under the same completeness rule. If no download carries them, counting
     rule 3 is restated to the named petitioner and patent owner only, and this is recorded as a substantive change and
     a limitation (fewer matched parties; a subsidiary litigating in its own name is lost in Tide v1 and found only
     through tiers B1 and B2 in Tide v2).
4. **How the header is read.** The operator downloads one batch. A script prints the column names and nothing else;
   no row values are printed or read until this amendment is hashed.

## Multiple testing (rule 4)

Tide adds **one** row to the BH family when it reports: Tide v1's PTAB final-written-decision arm, primary sample,
decided jointly with Tide v2 under the v2 draft's joint rule (one hypothesis, not two). The institution arm (secondary)
and the Earth arm (companion) add no rows. m moves from 113 (after Moon-T) to 114. Under Moon-T rule 15, Moon-T was not
supported, so Tide is tested at 0.05.
