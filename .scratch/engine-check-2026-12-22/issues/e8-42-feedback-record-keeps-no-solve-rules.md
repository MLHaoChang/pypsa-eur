<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-42 The planning record of the feedback run keeps no solve rules

Status: ready-for-agent (session_01G7qCuiPzkQ73oj517fTUXV)
Rank: B proposed
Found by: the merge lead, follow-up of #3218, 2026-12-24

`study_chain/feedback_store.py`, `_write_planning`, writes a planning record without `solve_rules`. In a project with a CO2 price that record reads out of date as soon as it is written.

**Do:** write the solve rules of the solve the record describes, with the helper the other records use (`study_chain/record.py` takes them). Lands before a page starts the feedback run.

**Tests:** a feedback run in a project with a CO2 price reads up to date right after it and out of date after a change of rule; without a CO2 price unchanged.
