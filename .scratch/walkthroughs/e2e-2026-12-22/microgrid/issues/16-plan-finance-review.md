# Plan for the finance review: E5-07 and issue 16

Status: done (#3138, #3180); merged 2026-12-29, checked against master 2026-12-30
Waits for: the finance reviewer's ruling on questions A to E, before any code

Two changes in `pypsa-gui/backend/services/finance/tax_layers.py`, in this order.

## 1. E5-07: each purchase takes the write-off open in its own year

Today every replacement and every later stage is written off on the schedule of the first build
(`engine.py` `_replacement_vintages`, `_stage_vintages`; `tax.py` `_vintage_classes`).

1. The resolver gets the purchase years of each asset (replacements and stages) and works out one schedule
   per asset and year: `schedule_for(class, pack, cod=<that year, the COD's month>, acquired=<the same date>)`.
   `_vintage_classes` takes the schedule of the vintage's own year.
2. A dated class that is closed in that year takes the pack's ordinary one:
   - Germany, `db_<rate>_<n>` outside the pack's `degressive_afa` dates: `afa_<n>` (§7 Abs. 1 EStG), the same years n.
   - Canada, `cca_43.1`: `_cca` already falls back to the half-year rule after the last programme year; it only
     has to be asked with the right year.
   - USA: the bonus share by the purchase's own date (`bonus_depreciation`), so a later purchase can also get more.
3. Each such change is said once: `depreciation_class_closed:<asset>:<year>:<class used>`, with a line in words
   on the finance page and in the case workbook.
4. `_refuse_dated_stage_classes` goes: a stage's schedule is now worked out for the stage's own year.
5. `afa_`, `sl_`, `slm_` and `macrs_` without bonus give the same schedule in every year, so the shipped
   templates keep their figures. Cases stored before the change read out of date.

Tests: the three cases of the issue against their hand-calculated NPV; the German window at 2027-12-31 and
2028-01-01; the Canadian steps 2029, 2030, 2032 and 2034; a US purchase from before 2025-01-20 bought again
later; the nine templates unchanged before and after; each fails without the code.

## 2. Issue 16 (CAMPUS-DEPR-1): a default class for campus electrical assets

Today a campus asset (component `campus:<kind>`, no carrier) has no default class, so the tax layers stay
empty until someone types one per asset.

1. A new cited rule in the `eu_de` pack, `afa_campus_useful_life_years`, by kind. `OwnerAsset` gets the kind, and
   `_default_class` reads the rule when the carrier has no life. The choice between straight-line and declining
   balance stays as it is and still needs the acquisition date.
2. A class typed in `depreciation_class_by_asset` wins.
3. Every default taken this way is flagged `depreciation_class_assumed:<asset>`; the page says "assumed" with
   the class and the source.
4. A kind without a citable line stays unset and is named, with the line that is missing.
5. The `eu_de` pack hash changes.

Source: AfA table "Energie- und Wasserversorgung", BMF letter of 24 January 1995, IV A 8 - S 1551 - 9/95,
BStBl I 1995 p. 144, section 1.2. Read in a copy on a third-party site
(<https://afa-tabellen.olexx-web.de/pdf/1-010-Energie-und-Wasserversorgung-1995-01-24.pdf>); the ministry's own
site answered 503, so the official file has not been seen.

| Kind | Years | Line |
|---|---|---|
| transformer | 20 | 1.2.16 Transformatoren |
| switchgear | 20 | 1.2.13 Schaltanlagen |
| capacitor_bank | 20 | 1.2.10 Kondensatoren |
| cable, high voltage | 35 | 1.2.9.1 Kabelleitungen als Hochspannungskabel |
| cable, low voltage | 25 | 1.2.9.2 Niederspannungskabel |
| shunt_reactor, statcom | none | no line found: stays unset |

## Questions for the ruling

**A. Scope of the table.** It covers works "für die öffentliche Versorgung bestimmt". A private campus is not
one, and the general AV table has no line for these kinds. Proposal: use it by analogy, and say so in the source
text and in the "assumed" words. Alternative: leave Germany unset too.

**B. The cable's life.** The table gives 35 years (high voltage) and 25 (low voltage). BFH, 14 April 2011,
IV R 46/09, para. 33 confirms 20 years for transformers but gives high-voltage cables up to 20 kV 25 years, citing
1.2.8.3, which in the copy read is an overhead line on wooden poles. Proposal: leave the cable unset and named
until its voltage reaches the finance asset. Alternatives: 25 for every cable; or 35 above 1 kV and 25 below, with
the voltage passed through.

**C. The other countries.** Proposal: `eu_nl` stays unset (its pack already omits lives as not citable).
Canada's Class 47 (8 %, transmission or distribution equipment) only once its line is read and cited, not yet done.
The USA stays with a typed class; asset class 49.14 is worded for electricity for sale (not checked either).

**D. E5-07, date of a later purchase.** Proposal: the COD's month in the purchase's year, so that a straight-line
schedule keeps today's figures. Alternative: 1 January.

**E. E5-07, Canada's Class 43.2** closed for property acquired from 2025. Proposal: a later purchase takes
Class 43.1, with the line of point 1.3. Alternative: refuse the case and name the asset.
