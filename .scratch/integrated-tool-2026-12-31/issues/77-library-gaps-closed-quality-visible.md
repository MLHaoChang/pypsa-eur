# Library: gaps closed, quality visible

Status: ready-for-agent
Blocked by: 76

Package B9 of `../plan.md`, step 3 of its order. Builder track: **Library**. Led by: planning lead. Reviewed by: GK A2, Finance, SP20.

## What

Missing entries the templates need (prices above 40 MVA, falling cost to 2050, European tariffs, load shapes, new grid codes), each with low and high value, source, year and a mark: sourced, assumed, yours. One check in CI: no value without source or mark, unit and money year. Values by year with the published points, a low, a central and a high projection and their sources; how a value between two published years and after the last one is found is stored and shown (LIBRARY-YEARS-1). History and several outlooks side by side: measured values, studies, country releases, grid operators and grid codes, estimates (LIBRARY-SOURCES-1), each with publisher, country, release year and licence; older editions stay, a new edition is added and never overwrites. Data whose licence restricts passing it on (for example the IEA) may be used internally: it is loaded into the organisation's own private library, never into this public repository, and an export or report names the source and warns before it carries such figures (LIBRARY-INTERNAL-1). Input: `.scratch/library-review-2026-12-31/series-*`. Outlooks (LIBRARY-OUTLOOK-1): Danish Energy Agency and TYNDP 2026 both held; TYNDP mainly for the later years. Regions (LIBRARY-REGION-1): US and Europe first. An entry that depends on place names its region; a value from the other region is never used silently.

## Done when

No value a template uses is unmarked; the check fails for a new one.

## Takes in

LIBRARY-DATA-1, library-gap-implementation

## From the review of all templates (31 December 2026)

- [ ] The value's region is stored and shown with it; where a region has none, the worldwide one is taken and named (LIBRARY-FALLBACK-1).
- [ ] Surcharge on prices for islands, household tariffs, monthly peak charges by region.
- [ ] US values by region as needed by task 92.

Size: +1 PR.
