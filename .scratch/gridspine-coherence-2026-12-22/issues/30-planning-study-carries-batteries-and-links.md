<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 The planning study carries batteries and process links

Status: ready-for-agent (plan GO; slice 1 starts once PR 3077 is on master)
Size: L
Review: GK A
Source: issue 10, which refuses them by name
Evidence: READ-ONLY
Related: 10, 23

## What

A project whose battery, store or process link exchanges power cannot be studied. The refusal can be lifted one type at a time, once every stage after the dispatch has what it needs.

| Needed by | Battery (StorageUnit, or Store plus Links) | Process link drawing power | Link between two grid buses |
|---|---|---|---|
| Dispatch and loads tables | signed MW per hour, a row of its own | MW per hour, reactive power | MW at both ends, losses |
| Load flow | converter reactive limits or power factor | power factor | converter reactive limits at both ends |
| Short circuit and strength | converter MVA and fault current | motor or rectifier contribution | converter MVA at both ends |
| N-1 and N-2 | outage of the unit | loss of the load | outage of the link |
| RAW and DYR | generator record and a converter model | load record | two-terminal or VSC record |

An idle one is not modelled either. A battery, store or link that exchanges at most 0.1 MW passes with a note under "About the dispatch source", but the study leaves out its fault contribution and its outage. A converter that is connected and idle still feeds a fault.

## Fix and acceptance

Needs a slice plan and the gatekeeper's GO. Suggested first slice: process links drawing power at a bus that already carries load.

- [ ] A type is carried through every stage in the table, or stays refused by name
- [ ] An idle one is modelled too: its fault contribution and its outage are in the study, and the note that they are left out is gone
- [ ] Converter and power-factor values are stated or asked for, never defaulted silently

## Files

`gridspine/producers/pypsa_nodal.py`, `gridspine/static/loadflow.py`, `gridspine/static/shortcircuit.py`, `gridspine/handoff/`

## Comments

**2026-12-22 · GridSpine gatekeeper, plan GO** for `plans/30-batteries-and-links.md` @3070d4f0, with conditions. Verbatim:

> **Answers: A to all five.**
> 1. A. No owner question: ALL-TEMPLATES-1 allows "missing" with its issue. Each PR carries the table of nine templates, naming issue 23.
> 2. A. The statement is a field with a source. Link carrier `DC` may prefill it (the PLEXOS import writes such links), shown and changeable. Two links with the same `physical_connection` (integrated design, issue 24) are one element.
> 3. A. No owner question: the control mode is missing data, which ACCURACY-FIRST-1 allows when the user is told. The note says that power factor 1.0 is cautious for low voltage, not for high voltage. File voltage control as its own issue now.
> 4. A. The campus study does not count grid-forming support either.
> 5. A, as long as the note also stands in the ledger of every bundle made from that run.
>
> **Conditions**
> - **E1. No silent skip.** `apply_dispatch`, `_apply_res`, `check_net_carries_hour`, `apply_fault_state` and `strength.scr` pass over a `kind` they do not know. One table says what each reader does with each kind; an unknown kind is refused. A guard test covers every reader.
> - **E2. Readers missing from the plan:** `drivers/capacity.py`, `drivers/connection.py`, `drivers/planning.py` with their `static/` modules, `strength_outages.py`, `contingency_set.py`, `psse_pack.py`, `dgs_writer.py`, `converter_controls.py`. Each one carries the element or refuses by name, in the slice that lifts the refusal.
> - **E3. Charging must count in the ranking.** Your own trial shows why: charging gives the highest import and the only N-1 severity above 0. Rank peak demand on all withdrawal: loads, processes and charging. `ibr_share` divides by injections only; today's sum of all rows would shrink with charging and raise the share. Hand values for a charging hour.
> - **E4. Status.** For the new kinds, 1 = connected, also at 0 MW, and 0 = not connected, no fault current. For wind and solar, 0 stays "curtailed, still feeding a fault". Two rules, each tested. An element switched off for the whole study gets no row, only its note.
> - **E5. Strength.** `scr` keeps using the minimum fault case, which leaves converters out. Test that a battery never raises the ratio at its own bus.
> - **E6. Process load.** `_apply_loads` spreads a bus's demand over all its load rows and refuses a bus that the table does not cover. A process needs its own path, tested on a bus with a load and on one without. An electrolyser behind a rectifier may be offered a motor share of 0, labelled assumed; other processes are asked.
> - **E7. Reuse of older tables.** A run without `grid_elements.json` never reads as "no elements". Its reuse keeps the "left out" notes and says to run the source study again. The file is checked by shape and by digest against the tables, and no path in it is opened.
> - **E8. Short ids** come from the element's own name, stay the same when other elements are added (unit edits are keyed by them), and a clash is refused by name.
> - **E9. Bus.** An element on a bus that the study's grid does not have is refused by name; `_ac_grid` is wider than that grid.
> - **E10. Export.** A value that the study does not hold is left empty and listed as "to be supplied", not filled with the solver's default. Data that a RAW or DYR version cannot carry (v33 refuses REECC1) is named.
>
> **Review:** mine and the second pass on every slice; Security on 1 and 2; UX from slice 2. Slices 4 and 5 come to me as a short plan first: motor share, and one outage for the two ends of a converter link.

Where the plan and these conditions differ, the conditions hold: charging counts as demand in the ranking (E3), and an element switched off for the whole study gets no row (E4).
