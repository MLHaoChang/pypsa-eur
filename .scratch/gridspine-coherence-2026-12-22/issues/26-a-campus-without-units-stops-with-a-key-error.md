<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 A campus without units stops with a KeyError

Status: ready-for-agent; partly done (#3110), checked 2026-12-30; left: Drafting a campus for an unsolved plan with all units at 0 MW still writes an unusable file without saying so.
Size: S
Review: GK GridSpine
Source: found while comparing the templates for the campus switches (#3100), 22 December 2026
Evidence: CONFIRMED on master 05ac647b and on the heads of #3074, #3075 and `claude/one-connection-checks` (66aaa977): none of them changes it.

## What

`draft_campus` leaves out every plant and battery the project has built at 0 MW. In a project that is not solved yet and has no fixed load, that is every unit: the template `eh_ipp_hybrid` before its first solve. The draft then has `units: {}`, and `build_campus` stops with `KeyError: "None of ['unit_id'] are in the columns"` (the table of units has no rows and so no columns). The user sees no reason.

Repro: `draft_campus(build_eh_ipp_hybrid())`, then `build_campus(draft.spec)`.

## Fix and acceptance

- [ ] `build_campus` refuses a campus without units by name (ContractError), with what to do: solve the project first, or enter the units.
- [ ] The draft of an unsolved project whose units are all at 0 MW says the same instead of a file that cannot be used.
- [ ] One test for each, on a small network of no particular site type.
