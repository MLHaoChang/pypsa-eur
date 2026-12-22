<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-01 (C): the AC power flow crashes on the data centre and the microgrid, marks the good solve as failed and blocks the workbook

Status: needs-triage
Area: E7 chain; the engine is E2's

Solve either template (optimal), then start the AC power flow. It ends in `KeyError: None`. After that:

- `/api/simulation/status` reads `failed`, condition `None`, for the solve that was optimal, while the project flow still says "fresh" for it;
- the load flow page says "The last solve did not produce a usable solution", which is not what happened;
- the results workbook is refused (409, "the last run recorded no input fingerprint") until the project is solved again.

**Reproduce.** `harness/e7_chain.py mg <out>`, step "AC power flow"; then `GET /api/results/workbook.xlsx`.

**Cause.** `pypsa` `sub_network_pf_singlebus` reads the slack generator of an island of one bus. `hospital` and `it_bus` lie behind a Link and hold only loads, so they have none. Called from `services/solver/pf_seed.py:71`. The worker in `routers/simulation.py` (`_worker`, power flow stage) then writes its own failure over the solve's status.

**Fix.** Give an island without a generator a stated reference (or leave it out by name), and keep the solve's status and fingerprint when only the power flow fails. Test: solve, power flow, then status "optimal" and a workbook, on both templates.

**Checked.** #3073 changes `pf_seed.py` but crashes the same way.
