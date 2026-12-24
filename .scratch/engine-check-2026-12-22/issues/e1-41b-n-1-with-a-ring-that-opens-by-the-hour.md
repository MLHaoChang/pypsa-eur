<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-41b N-1 security with a ring that opens in some hours only

Status: needs-triage
Rank: C
Found by: the builder of E1-41

E1-41 opens a ring in the hours in which one of its lines or transformers can carry nothing. PyPSA's N-1 solve has one table of outage factors (how a lost line's power moves to the others) for all hours. In a ring that is open in some hours and closed in others, that table is wrong in part of them. So N-1 is refused there: the readiness check names the line, and the solve stops before it starts.

A line that is shut in every hour is no problem: it is left out of the table. Nor is a line outside every ring.

**Do:** compute the outage factors once per group of hours with the same lines open, and write the N-1 limits per group. The groups exist already: `services/solver/open_branches.py::by_opening`.

**Done when:** random networks with other lines shut in each hour match one N-1 solve per hour with those lines deleted, and the refusal is gone.
