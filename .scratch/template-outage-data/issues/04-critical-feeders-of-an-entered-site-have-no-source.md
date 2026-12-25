<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The two critical feeders of an entered site have no sourced failure data

Status: done (branch `claude/cable-length`)

Decided with GK A2 and UX, 25 December 2026: both feeders are the class "Buried cable" without a length (good 1 km, bad 43.8 h/yr), the length is asked in Properties, and a goal that is reached only because the two feeders fail independently is not decided until the user states that they share neither trench nor board. No common-cause share is assumed: none is published.

`project_templates/eh_site.py` gives each of the two critical feeders 0.5 % of the time out and 72 h to repair. The pair has no source and is one value, not a good and a bad case (found by GK A2 in the review of #3295).

What it means today: 0.5 % is 43.8 h/yr per feeder. One kilometre of buried cable with two terminations is out 1.95 h/yr in the good case and 5.83 h/yr in the bad one (`.scratch/assumed-ranges/other-lines.md`), so the value is on the safe side for one feeder. The two feeders fail independently, so the pair is out together for 0.22 h/yr.

What is needed:

- a feeder length per site (integrated design, issue 37, asks the user for it), then both cases from `hospital_feeder_range(length_km)`;
- the shared cause of both feeders (one route, one switchboard), which matters more than either rate: a share of 5 % adds about 2.2 h/yr at today's value.
