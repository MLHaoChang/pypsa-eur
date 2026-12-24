<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-53 In a ring, an electric bus not called "AC" splits power by resistance

Status: ready-for-agent (session_01G7qCujjHeZbTFZ2ns8JWbG), after E1-42
Rank: A proposed by GK A
Found by: GK A while checking batch 36; older than that batch, 2026-12-24

In a ring of lines power splits by reactance x. PyPSA's solve does that only for the bus carrier "AC" (`networks.py`: `x_pu_eff.where(is_ac, r_pu_eff)`); any other name gets resistance, as for direct current. Since #3337 the app counts "electricity" and an empty carrier as electric, and gives no warning.

Run through the app by GK A, ring of three lines with x and r in different proportions, same network each time:

| Bus carrier | Power the solve lets through | Split in the solve | Split in the linear load flow |
|---|---|---|---|
| AC | 15.0 MW | 10 / 5 | 10 / 5 |
| electricity, or empty | 10.71 MW | 10 / 0.71 | 7.14 / 3.57 |

The solve and the load flow contradict each other on the same project. With the same x/r on every line there is no error. The reserve margin copies the solve and is off by the same amount.

**Do:** x for every electric bus that is not direct current, in the solve (`open_branches.define_voltage_law`), in the margin (`margin_flow.impedances`) and in the N-1 factors, from one shared function that uses the app's one list of electric carriers. Plans solved before with such a ring read out of date (engine revision number from the merge lead).

**First check:** does a shipped template or an import path make such buses with a ring? Write the answer here; it decides how soon this lands.

**Tests:** the ring for each carrier name in the list, solve against the load flow; direct current still by r; a ring that mixes names; templates before and after.
