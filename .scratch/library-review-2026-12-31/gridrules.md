# Library review, group `gridrules` (31 December 2026)

Files: `gridspine/templates/data/grid_codes.yaml`, `wecc_generic.yaml`, `case39_units.yaml`, and the project drafts.
Table: `gridrules.tsv` (51 rows).
Counts: fine 21, missing 15, outdated 6, unmarked 5, wrong 3, two values 1.
None of this was in the earlier library work (`.scratch/gridspine-library-eu`, `.scratch/library-gap-implementation`), which covers costs and equipment. The one known item is the inertia of machine `G_BUS_33`, flagged in the file's own header.

## The ten findings that matter most

1. **The large-load placeholders are behind European law.** `load_ramp_mw_per_min` (30) says "no public code sets a MW/min ramp". Spain's Real Decreto 1064/2026 (in force 1 January 2027) sets "100 MW/min" for demand of 50 MW and more until a ministry resolution replaces it. The Dutch operators' proposal of 18 May 2026 sets 20 % of maximum capacity per minute for power-electronic loads of 10 MW and more, which is 2 MW/min at 10 MW and 20 MW/min at 100 MW. Effect: a 100 MW data centre that passes at 30 MW/min fails the Dutch value by half; the battery that smooths the ramp is undersized by about that much.
2. **The ride-through band for the load itself is far too mild.** `lcl_ride_through_band` is 0.8 to 1.1 pu for 1 s and cites only a PJM proposal. The Dutch proposal asks a load to stay on at 0 pu for 0.15 s, be back at 0.85 pu within 3 s and restore 90 % of its power in 0.5 to 10 s. Spain's decree asks data centres, hydrogen and charging sites from 20 MW to ride a dip profile (its Figura 18; the numbers are in a figure I could not read), to cut load only below 0.7 pu, and to be back at 85 to 110 % within 500 ms. Ireland approved the same kind of rule on 22 September 2026. Effect: pass or fail flips; it decides the UPS and battery design of the data centre, hydrogen and truck-charging templates.
3. **The default profile binds fewer sites than it seems.** `eu_rfg_dcc_ce` is the default for every study. The DCC applies to "new transmission-connected demand facilities" (Art. 3(1)); a 10 to 100 MW site on a distribution grid at 20 to 110 kV is outside it. Its 48 % reactive range and voltage bands are then indicative only, and the national rule decides. The profile does not say so.
4. **Battery ride-through is cited to a law that excludes batteries.** The `frt` row names "BESS, PV" under RfG Art. 14 and 16. RfG Art. 3(2)(d): the Regulation "shall not apply to ... storage devices except for pump-storage". National rules bind the battery (Germany's VDE rules, Spain's decree). The draft RfG 2.0 brings storage in, but it is not adopted.
5. **No national profile exists, and that is what a European site needs.** Missing: Germany (VDE-AR-N 4110:2027-01, 4120:2026-12, 4130), Spain (RD 1064/2026 and RD 1032/2026), the Netherlands (Systeemcode 2026 and the proposal), Ireland (Grid Code with MPID 345, and the rule that data centres from 10 MVA bring their own dispatchable capacity), Great Britain, Denmark. See the table below.
6. **The generic inverter set recovers too slowly.** `wecc_generic.yaml` copies WECC's example record correctly, but that record is "for illustration only". The same guideline's table of typical values gives `rrpwr` 10.0, not 1.4. At 1.4 a unit needs about 0.64 s to reach 90 % of power after a fault, so it misses the 500 ms recovery rules of Spain and Ireland in any dynamic pack built from it. Seventeen more values sit outside that guideline's own typical values or ranges, among them `dpmax` 1.0 (a battery then needs a full second for a full power swing; typical 999).
7. **Two generic inverter sets disagree.** `case39_units.yaml` and `wecc_generic.yaml` are both called generic WECC: `rrpwr` 10 against 1.4, `imax` 1.1 against 1.0, `vdip` 0.9 against 0.5, `lvplsw` 1 against 0, and five more. The case39 set equals WECC's typical table cell by cell but is tagged "assumed" with no source.
8. **A 60 Hz frequency deadband is used for Europe.** `repc.fdbd1/fdbd2` of ±0.0006 pu is 30 mHz at 50 Hz, so every plant behaves as a full frequency-sensitive unit. The RfG's over-frequency mode starts at 50.2 to 50.5 Hz, which is 0.004 to 0.010 pu. Effect: the simulated battery or PV answers small frequency moves that a European plant would ignore.
9. **The current-distortion screen uses a superseded edition.** IEEE 519-2014 was replaced by IEEE 519-2022. By published summaries (the standard is paid), even orders moved from 25 % of the odd limit to 50 % up to the 6th and 100 % above. The screen is 2 to 4 times too strict on even orders. It is also a US standard; European operators judge by shares of the IEC planning levels.
10. **One US row is out of force, and no profile carries an edition.** PRC-024-3 was retired when PRC-029-1 took effect (1 October 2026, a date I derived from NERC's plan and the order's effective date of 28 August 2025), yet the row still applies it to inverters. No profile says which edition it holds, whether it is in force, or what replaces it.

Smaller: the EU profile lacks the time-limited voltage tiers (1.118 to 1.15 pu and 1.05 to 1.10 pu for 20 to 60 min), the reactive capability of on-site PV and wind (RfG Table 9: range 0.75 of Pmax), and the generator size classes (B from 1 MW, C from 50 MW, D from 75 MW as ceilings). The harmonic and flicker levels are the high-voltage ones at every voltage, which is too strict for a 10 to 35 kV connection. `G_BUS_33` inertia is 38.6 where the file's note says the published table has 28.6 (summed inertia 1.3 % high with the 500 s equivalent, 4 % without).

## Each code: edition, in force on 31 December 2026, successor

| Code | Edition in the library | In force 31 Dec 2026 | Announced successor | Text public |
|---|---|---|---|---|
| EU RfG | Reg. 2016/631 | yes | RfG 2.0: Commission consultation July 2026, final text expected early 2027 (FNN, 25 Aug 2026); adds storage, vehicle-to-grid, grid-forming. Adoption not found | yes |
| EU DCC | Reg. 2016/1388 | yes | DCC 2.0, "considerably delayed" (Dutch operators, May 2026); no draft found | yes |
| IEC TR 61000-3-6 / 3-7 | 2008 (edition not named in the file) | yes | none found | no, paid; values not opened |
| IEEE 519 | 2014 | no, replaced by 519-2022 | - | no, paid; summaries used |
| NERC PRC-029-1 | -1 | yes, from 1 Oct 2026 (derived) | - | yes; not re-opened (link returned a web page) |
| NERC PRC-024-3 | -3 | no, retired; PRC-024-4 for synchronous machines | - | yes |
| IEEE 2800 | 2022 | yes, where adopted | - | no, paid; the file uses MISO's summary |
| US large loads | none binding | FERC order of 16 July 2026 told NERC to file by 31 Dec 2026; ERCOT rule in force 1 Aug 2026 | NERC standards, filing due today | yes |
| Saudi code | no text | not checked | not checked | not checked |
| Germany VDE-AR-N 4110 | absent | 2027-01 edition published 4 Dec 2026, in force 1 Jan 2027; the edition it replaces is in force today (not named on the notice) | itself | no, paid; FNN notice used |
| Germany VDE-AR-N 4120 | absent | 2026-12 edition in force since 1 Dec 2026 | draft A1 (grid-forming batteries) | no, paid; FNN notice used |
| Germany VDE-AR-N 4130 | absent | yes, with A1:2026-06 | full revision in work, 2027 | no, paid |
| Spain | absent | RD 647/2020 and Orden TED/749/2020 today | RD 1064/2026 from 1 Jan 2027 (adds to them) | yes |
| Netherlands | absent | Systeemcode elektriciteit 2026 | proposal BR-2025-2133 for loads from 10 MW; regulator's decision not found | yes |
| Ireland | absent | Grid Code with MPID 345, approved 22 Sep 2026 | distribution-code change announced | operator paper and law-firm summaries used |
| Great Britain | absent | Grid Code; GB rows of the DCC | demand ride-through change: not found | not opened |
| Denmark | absent | national DCC requirements v3 of 24 Nov 2023 (search summary) | not found | not opened |

## What was checked and how

- `grid_codes.yaml`: all four profiles. The seven entries tagged `code` in the EU profile were read against the adopted texts of both regulations; all hold. The 49 harmonic orders were checked for internal consistency only. US status claims were checked against the FERC order, the Federal Register and NERC's plan.
- `wecc_generic.yaml`: the WECC PV guideline was downloaded and the three example records read; every value copied from them matches. The set was then compared with the guideline's tables of typical values.
- `case39_units.yaml`: structure, tags and the inverter set against WECC's typical table.
- Top five findings were read a second time in the downloaded texts (DCC Art. 3 and 15, RfG Art. 3, BOE decree, Dutch proposal, WECC record).

## What was not checked and why

- IEC, IEEE 519, IEEE 2800 and VDE texts: paid. Their numbers stay "assumed" or "summary".
- The Spanish dip profile and over-voltage profile: they are figures, not text.
- The classic 39-bus machine table: the book is not public; the open Cyprus set is a different data set.
- PRC-029-1's own table, the battery guideline line by line, the Saudi code, France, Italy, the Nordic countries, GB engineering recommendations.
- Status of RfG 2.0, the Dutch proposal and the Northern Irish change after August 2026: no source found.

## What to add to the library

1. Three fields on every profile: edition, in force from and to, successor. A fourth: connection level it binds (transmission, distribution, both).
2. National profiles, Spain first because its text is public and complete, then the Netherlands (marked proposal), Ireland, Germany (limits entered from the user's own copy, since the text is paid).
3. Large-load keys with low and high values: ramp (2 to 100 MW/min by country and size), step, ride-through curve, recovery time (0.5 to 10 s), rate of change of frequency (1 to 4 Hz/s).
4. For the EU profile: timed voltage tiers, reactive capability of on-site generation, generator size classes, and a storage note.
5. A medium-voltage harmonic and flicker table beside the high-voltage one.
6. One generic inverter set from WECC's typical tables, a European frequency deadband, and a grid-forming set for batteries.
