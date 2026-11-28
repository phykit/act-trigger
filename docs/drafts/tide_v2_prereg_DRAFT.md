# DRAFT, not frozen: Project Tide v2 (Tide with a survivorship-corrected security master)

Status: draft of 28 November 2026 for operator review. It must be frozen before Tide v1's PTAB arm is run, so that neither version can be chosen after the event.

## Relationship to Tide v1

Tide v2 is Tide v1 (`prereg/tide_prereg.md`, SHA-256 23a74a67...) with three changes and no others. Every rule not mentioned here is Tide v1's rule, word for word.

1. **Security master and prices (replaces Tide v1 item 6 and limitation 1).** Parties are matched against EDGAR's current company list plus EODHD's active and delisted US lists, on normalised name and listing dates; daily prices come from EODHD. A delisted company is kept if its price history covers 260 trading days before day 0 and ten after.
2. **Parties (adds to Tide v1 item 3).** A side whose named party is not itself listed is resolved to its listed parent by the resolver's tiers A, B1 and B2 as defined in the Moon-T draft (court disclosure, Exhibit 21, GLEIF with a relationship in force on day 0). Tier C (AI) is not used in Tide v2.
3. **Secondary statistics (adds).** The volatility-scaled net return SN (Moon-T rule 12), the date-clustered bootstrap and the Kolari and Pynnonen test are reported beside Tide v1's statistics. They do not decide Tide v2.

## Joint decision rule (binds Tide v1 and v2)

- Tide v1's PTAB final-written-decision arm remains primary and is the row entered in the Holm family with Moon-T.
- A trading claim from Tide needs SUPPORT under v1 and under v2. SUPPORT under v1 alone is reported as "Support, not robust to survivorship" and is not paper-traded.
- Both versions are run once, on the same fetch of PTAB decisions, after both specifications are frozen.
