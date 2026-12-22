<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 The campus draft drops or revives elements without listing them

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/A/a3_campus.py`, `a4_more.py`, `repro/B/b3_draft.py`, `repro/D/t12_silent.py`
Related: `.scratch/grid-compliance/issues/01r` (the opposite direction)

## What

Not read and not in `skipped`: the Transformer component, shunts, a Store on an AC bus. A Link's AC output at `bus2` is described as "between non-electrical buses". Inactive elements are drafted live (fault level 34.3 against 21.2 kA with an inactive genset). When any Link touches the connection point, imports over Lines are not counted (10 MW read, 40 MW real). Shipped templates use Links and are not affected; every PSS/E and PowerFactory import is, because its transformers arrive as Transformers.

## Fix and acceptance

Slice 1: honour `active`, count every branch at the connection point, list everything not read, close the hourly balance or say by how much not. Slice 2: draft Transformers with their own x, r, taps and solved rating.

- [ ] An imported grid with transformers drafts and matches its source load flow (slice 2)
- [ ] Shipped templates draft byte-identical

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/campus.py:724-911, 1046-1053`

## Comments

Slice 1 plan as sent to the gatekeeper, 2026-12-22 (all in `gridspine/producers/campus.py`): a component with `active` False is not drafted, and is listed. Transformers (until slice 2), shunts, Stores, and a Link port (bus2 and up) on an AC bus with its peak MW are listed by name. A bus that only switched-off branches connect is left out with its elements, and listed; a bus nothing connects is still refused by `build_campus`. Import at the connection point is the flow of every Link port, Line and Transformer there plus the units on that bus. On a solved network the draft checks each hour that units + import - losses of the drafted branches close, and otherwise notes the largest gap.

Plan GO, GridSpine gatekeeper, 2026-12-22. Conditions, verbatim:

1. State the import formula with signs: net grid import = flow from the connection-point bus into its branches + loads there - generation and storage there, leaving out the `GRID_CARRIERS` generators, which are the grid. Use the port at that bus, so line and link losses are not counted twice. Cross-check it in a test against the grid generator's own dispatch.
2. This changes `campus_hourly`, not only the draft. So "templates unchanged" covers `campus_hourly.csv` and `campus_pcc.csv` of a solved template too, not only the YAML. If any import figure moves, list it before and after, and say what it does to peak import (P_ref) and the compliance rows.
3. `campus_hourly` on an existing campus file whose element was switched off after the draft: it never reports that unit as in service. `_active` returns True for every single-period network today. Test single- and multi-period.
4. Keep `pcc_tie_open` fail-closed. Only `active` False makes a branch non-conducting; anything it cannot read conducts, and so does a branch outside its build window unless you judge it per period, with a test. `_open_tie_rating` leaves out switched-off ties.
5. Balance note: state the tolerance, name the period, hour and signed MW, and count a Link's losses from its ports. An unsolved network says the balance was not checked. A NaN in any flow reads "not checked", never "closes".
6. The draft's note goes out of date after a re-solve, because the run calls `campus_hourly` again. Name that as open and point to issue 02, whose acceptance asks for the run-time balance.
7. A switched-off connection-point bus is refused by name. A bus is left out only when every branch to it is switched off; elements that go with it are listed one by one.
8. With a DC 14 layout, `_unit_tree` also honours `active` (a switched-off feeder or storage unit), with a test.
9. Q2: yes, list Stores on non-AC buses too. Generators and loads on such buses are already listed, so silence would be the exception. "Byte-identical" then applies to the campus file; list each template whose notes gain a line. Word it so a hydrogen Store does not read as a fault.

Slice 2 (Transformers), early view: agreed. Name three-winding star legs and phase shift, do not approximate them. If leaving a transformer out cuts off part of the campus, the draft says so by name. "Matches its source load flow" needs the loads' own Q and the shunts, so the plan either carries them or states a narrower test that is honest about the difference. Its plan goes to the gatekeeper first.

For all: each condition has a test that fails on master or when its guard is reverted, and the PR body names what is skipped.

Build notes, 2026-12-22. `tests/gridspine/test_campus_draft_lists_all.py` holds the tests, written before any code and NOT RUN yet: check that each fails on master for the right reason, and fix the test where it does not. The producer is untouched. Design they assume:

- `_switched_off(df, name)`: True only for a readable False. pypsa 1.1.2 has `active` on every component except Bus, so "a switched-off connection-point bus" means one that only switched-off branches join: refused by name.
- A branch is a Line, a Transformer, or a Link with both ends on AC buses. Check `active` first in each loop, before the bus, carrier and rating checks. `_unit_tree` considers active elements only.
- Import in `campus_hourly`: every active Link port (bus0 and up), Line and Transformer at the bus, plus loads there, minus generators outside `GRID_CARRIERS`, storage units and Stores there. With no branch there, the grid generators' dispatch as today.
- `_active` returns False for a switched-off element, single- and multi-period.
- `pcc_tie_open` and `_open_tie_rating` leave out switched-off branches. A branch outside its build window conducts.
- The balance line reuses `campus_hourly` on the drafted spec: units + import - (p0 + p1) of every active Link and Line between AC buses, the replaced feeder of a DC 14 layout included. Above max(0.1 MW, 0.1 % of the hour's load) it states period, hour and signed MW. A ContractError, a NaN or an unsolved network reads "not checked".
- Still to write: the backend test through the draft route, the template comparison (YAML, `campus_hourly.csv`, `campus_pcc.csv`), the release note, and the pointer to issue 02 (condition 6).
