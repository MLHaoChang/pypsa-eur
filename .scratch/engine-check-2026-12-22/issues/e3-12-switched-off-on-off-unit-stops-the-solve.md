<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E3-12 A project with a switched-off on/off unit can't be solved

Status: built in #3362 (batch 36); its behaviour checked with 52 more tests by the builder of E1-36, 2026-12-24
Rank: B (the run fails, no wrong figure; the reason given helps nobody)
Found by: second pass (18), POST /api/simulation/run on claude/batch-1222-65 @12ecf29b, 2026-12-24

A committable unit with active = False stops the solve with only 'Generator-status' (when it is the only on/off unit) or "not all values found in index 'name'" (beside another one). Cause in PyPSA 1.1.2: a plain n.optimize() stops the same way, for generators and links.

**Do:** `inactive_parts.py` hides `committable` of switched-off units while the model is built and puts it back afterwards, also when the solve fails. Test: same objective as with the unit deleted; alone and beside another on/off unit; on/off and relaxed; staged with a unit whose build year is later (is it hit as well?). Second pass (18) has a script with random cases.

Added (2026-12-24): a switched-off generator also stops the solve when any fixed-size generator has a ramp limit, with or without on/off units ("mask: coordinate values"; plain PyPSA too). Same fix. A unit with a later build year solves correctly.
