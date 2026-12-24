<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 P7: grid checks on the final design

Status: needs-info; waits for 01, GridSpine 02, 03, 17
Size: M
Review: GK GridSpine, second pass
Blocked by: 01, GridSpine 02, 03, 17

**Goal:** One verdict for this design with this control strategy, and a limit or remedy for each failed check.

**Files:** `services/integrated_design/compliance.py` (new), `control_strategy.py`, `campus_island_cuts.py`.

## Conditions

1. GK GridSpine (7) gave the table in `site-types.md` a GO with T1 to T8. The class follows the connection and each unit, not the site type: demand rules at the connection, generator rules for each wind, solar or genset unit. Class and source are facts the user can change. Scope articles were read in the UK version; check them against the EU text before the app cites them.
2. A check that has no meaning says "does not apply" with the reason. Today the microgrid passes checks of a grid connection that delivers nothing.
3. The engine's own words (`not_rated`, `not_rechecked`) are translated to "unknown", never to a pass.
4. Each failed check names the limit for the search or the remedy.
5. Known faults to clear first: issues 23 to 26.
6. Batteries: both EU texts leave storage out; a requirement on them is marked assumed.
7. With the microgrid's sea cable open, strength against the grid "does not apply"; the island's fault level, frequency and grid-forming checks take its place, against the site's own limits, marked assumed.
8. Rows to add from the campus study: voltage stability, subsynchronous interaction, protection and earthing in the island, switchgear rating

**From issue 26** (`.scratch/generating-plant-reactive/handoff.md` on `claude/generating-plant-reactive`): this package replaces the sizing of the compensation by the rule for demand sites. For a generating plant the sentence "the case is not compliant without it" has to change in three places: `CampusInvestmentSection.tsx`, the chat tool's text in `campus_electrical.py`, and the flag of the investment case.

9. The checks run on the equipment list the joint optimisation gives back (issue 08, condition 9). Words and totals by INPUT-ASSUMED-1, battery reserve time by RESERVE-TIME-1, no reserve on capacitor banks (CAP-RESERVE-1): `../spec.md`, Compliance.

10. **APPLY-LOSS-1** (`../spec.md`, Compliance): each transformer whose loss separates the site gets the verdict of the island check (E8-41, field `loss`). Failed: a failed check. Not judged: an open check. Today `Compliance` in `contracts.py` only asks for a named strategy; that is not enough for a pass.

## Tests, each with a mutant that fails it

- A site with one transformer: the strategy is named and the loss fails, then the loss is not judged. Neither reads "Validated". Mutant: the name alone passes.
- One design that fails on voltage: the next round contains the limit and passes.
- A run that stopped early never passes on the rows it wrote.
- The user's own campus study is unchanged after the run.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | works, per period |
| Microgrid | island checks; connection checks do not apply |
| Microgrid, staged | the same, per period |
| Hybrid plant | as a generating plant; cable class missing |
| Hydrogen | as a demand site; fault level missing |
| Hydrogen, staged | the same, per period |
| Ammonia, staged | as a demand site, per period; fault level missing |
| Concentrator, staged | as a demand site; mill starts dip the voltage by 30 % against 3 %; fault level and transformer class missing |

## Conditions of GK GridSpine (7), GO as a plan

- **P1.** In the table, "as a demand site" means demand rules at the connection and generator rules for each generating unit.
- **P2.** "Does not apply" comes only from a site fact, with its reason. An error, a missing input or a missing table is unknown or not run.
- **P3.** Equipment the campus study adds changes the design: it gets its cost and a new id, and steps 3 and 4 run again where it changes failures or the network. A pass with measures is never shown for the design without them.
- **P4.** The control strategy is chosen first and written into the private campus file, then the checks run. If the proposal changes a unit's control later, strength, frequency and island checks run again.
- **P5.** Rows planned are compared with rows written. The result names the hours checked; the study picks critical hours, not the whole year.
- **P6.** Issues 23 to 28 first. A test per template: no check ends in an error for lack of a load or of a second connection.
- **P7.** Also blocked by G1, for the class of each unit and connection.
