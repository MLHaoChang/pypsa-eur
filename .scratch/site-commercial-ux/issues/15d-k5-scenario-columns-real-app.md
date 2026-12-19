<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15d The party's scenario columns are not shown for a branched scenario, and not checked in the real app

Status: done
Parent: issue 15 (K5), box 3. Found in the 2026-12-19 audit.
Model: sonnet. Review: UX.

## Problem

`GET /api/results/party-scenarios` reads only a project's sensitivity runs (children with a `sensitivity_case.json`, written by the chat's `run_sensitivity_sweep`). A scenario the user branches from the project, solves and runs the case on has its own stored party NPVs but is not listed, and the view says nothing about it. The box asks for "the project's scenarios", "so a tenant can compare designs". With the chat off, no sensitivity run can be made, so the table has never been seen in the real app.

## Evidence

2026-12-19, rig `shots/k5-e2e/shoot.mjs`: the solved DC base (20 MW PV) was branched with `POST /projects/{base}/scenarios` (type `scenario`), the PV set to 40 MW, solved, case run. The scenario's own report: landlord €15.1 m, tenant €6.5 m. The route then returned `{"scenarios":[]}` for landlord, tenant and site; "Across scenarios" did not render.

## Acceptance criteria

- [x] Decide which projects count as the base's scenarios for the party columns: sensitivity runs only (and say so in the view) or also branched scenarios with a stored case. **Decided (owner, SCU15D-SCOPE-1, 2026-12-19): both.** The columns list the base's sensitivity runs and the scenarios branched from it (`POST /projects/{base}/scenarios`) that have a stored case report. A branched scenario with no stored case (not solved, or no report) is not a column: the route returns it under `omitted` with a sentence and the view names it under the table.
- [x] A branched scenario with a stored report appears with its party NPV, or the view says why none is shown.
- [x] Real-app run: a base and a second design side by side for the tenant, light and dark small shots.

## Done (2026-12-19)

- Route `GET /results/party-scenarios` adds `services.results_workbook.party_scenarios.gather_branched`; the chat tool `get_party_scenarios` is a wrapper over the same route handler, so chat and route agree. A branched scenario is read from its own stored report with no likeness check against the base (a design differs by intent); a stale solve lists as `out_of_date`.
- Tests: `test_party_scenarios_route.py` (branch listed, unsolved branch omitted with why, inaccessible branch leaks nothing), frontend `PartyScenarios.test.tsx`.
- Real app, rig `shots/k5-scenarios-rig` (`k5d-across-scenarios-tenant-{light,dark}.small.png`): base plus a PV 40 MW branch for the tenant, and a branch taken before the base was solved, named "not shown, it is not solved".
- Finding: a saved then reopened case reads stale (`changed: ['dispatch']`), so the saved branch's row reads "Out of date" rather than a figure. Reproduced on master; it is `.scratch/dispatch-digest-save-roundtrip/issues/01-dispatch-digest-differs-after-save.md` (open), which also blocks the workbook Scenarios sheet. Removing the template's idle storage did not cure it.
