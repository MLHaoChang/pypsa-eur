<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 32 A full year in the templates, and what else stands before "Validated"

Status: plan OK by the planning lead with the changes below (plan `.scratch/template-year/plan.md` on `claude/template-year` @77cbade0), next GK A2; builder session_01G7qCukHGVUFSaoJMnTKovM. The run itself needs 11
Size: M for the plan and the first template, S for each further one
Review: GK A2; UX for the words; the owner sees changed sizes before a merge
Blocked by: - for the plan and the builders; REAL-RATE-1 on master before any table of sizes

**Goal:** The final run of a template uses 8,760 different hours, so that the word can be reached.

**Why:** VALIDATED-1 (owner, 22 December). A week repeated for the year refuses the word when load or weather changes over the year; so does the concentrator's window.

## What each template needs

Counted on 22 December by building all nine. Beside this list every template also needs the load flow of the outage states (07) and passed grid checks (09, 23 to 28).

| Template | Hours in the model | Full year | Failure data |
|---|---|---|---|
| Data centre, single and staged | 168, repeated | missing | rooftop solar |
| Microgrid, single and staged | 168, repeated | missing | solar, wind; sea cable delivers nothing |
| Hydrogen, single and staged | 168, repeated | missing | wind, solar |
| Ammonia, staged | 168, repeated | missing | wind, solar, synthesis, store and tank |
| Concentrator, staged | 1,030 in a row, scaled to the year | the builder can do it (`time_base="year"`); one study solve takes about an hour | crusher, mills, flotation, solar |
| Hybrid plant | 8,760 | **there** | wind, solar |

Failure data are issue 30, for all rows.

## Conditions

1. Generic: one way to give a template a year, not one per template. `eh_site.year_snapshots` checks a year already (8,760 hours in a row, no 29 February); reuse it.
2. The week stays the default for the first look, since it solves in seconds. The final run takes the year. Which one a figure comes from stands beside it.
3. Where the year's load and weather come from is stated per series, with its source and licence. A synthetic year is marked assumed; it does not refuse the word, a repeated week does.
4. The user can load a year of their own. A series that is still a repeated week is found by comparing the weeks, not by a flag.
5. Sizes can change with a year. Table for all nine templates: sizes, cost and shortfall on the week and on the year.
6. Measured: time and memory of solve and simulation on a year, per template, with the number of cores (RUNTIME-24H-1).
7. The seasonal store of the hydrogen and ammonia sites: a week cannot show it. Say in the table what the year changes.

## Tests, each with a mutant that fails it

- 52 copies of one week, given as 8,760 hours, are recognised and refuse the word.
- A site with constant load and nothing that depends on weather or price: the week does not refuse it.
- One changed hour in the year changes the fingerprint and marks the result out of date.

## Planning lead on the plan, 22 December

1. **Approach and six slices: yes.** Slices 1 and 2 may start after GK A2's OK.
2. **A weekly load shape would refuse the word by the plan's own rule.** Loads written from the app's shapes "on the 2024 calendar" are 52 equal weeks unless something changes over the year. And one holiday would then hide 51 copied weeks. So: (a) GK A2 rules when a series counts as repeated, by the share of equal weeks and not by "all or none"; (b) each shipped load carries a seasonal course with its source, or the template says it does not get the word. The user cannot declare it away (VALIDATED-1).
3. **`TimeBasis`:** #3098 stays as it is, since P0 never gives the word. Slice 1 adds the field for the repeated series, optional, agreed with P0 (6). It must be on master before the final run (11) can say "Validated".
4. **Run time:** the full year is solved for the baseline and to confirm the chosen design, not in every round and not per set. Budget to plan with: at most six staged full-year solves in 24 h. If the confirmation needs a larger design, that solve counts too. Measure one staged solve alone on 4 cores as well.
5. **Weather licence, solved:** NASA POWER is CC BY 4.0 by its entry in the AWS open data registry (https://registry.opendata.aws/nasa-power/, read 22 December): "no restrictions on the use, access, and/or download", with the request to cite. Name source, licence and date beside the series. Second source with a clear licence: Deutscher Wetterdienst, CC BY 4.0 (https://opendata.dwd.de/climate_environment/CDC/Terms_of_use.pdf), stations in Germany.
6. **The same weather year stands in every period** of a staged site: say so beside the figures. "One weather year" goes to GK A2 and UX for the fixed list beside the word.
7. The repair check in slice 1 touches the files of #3101 and #3111: build it on them.

**23 December:** the reader (slice 1) is #3155.
