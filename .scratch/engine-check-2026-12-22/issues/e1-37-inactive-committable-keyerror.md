<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-37 A switched-off on/off unit stops the solve

Status: built in #3362 (batch 36); its behaviour checked with 52 more tests by the builder of E1-36, 2026-12-24
Rank: B proposed (GK A confirms)
Found by: GK A, reviewing #3259; not reproduced by the coordinator

A unit with on/off operation (`committable`) that is switched off with `active` = False stops the solve with a KeyError from PyPSA. The user sees a failed run without a usable reason.

**Do:** reproduce it on master first. Then leave such a unit out of the on/off rules before the solve, so the run finishes as if the unit weren't there. Check staged plans, where a unit is active in some periods only, and links as well as generators.

**Done when:** a network with a switched-off on/off unit gives the same result as the same network without it.
