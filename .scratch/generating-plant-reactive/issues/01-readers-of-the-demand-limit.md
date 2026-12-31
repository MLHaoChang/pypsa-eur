<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01: Two checks still hold a generating plant to the reactive limit for demand sites

Status: needs-triage

Found while landing issue 26; GK GridSpine asked for it as a follow-up. Master behaves this way already.

- `services/adequacy/grid_readiness.py`, `_reactive_row` ("Reactive power range at the PoC"): judges every site against the profile's `q_range_demand`. A generating plant can read "pass" here while the campus check says that this limit does not apply. This is a possible false pass.
- `gridspine/static/connection.py`, `q_lead` and `q_lag`: pass or fail on the same limit, also for a facility with a load of 0 MW.

Use `is_generating_plant` or `site_class` in `gridspine/ingest/campus.py` for the class. Both checks run without a campus file, so the issue has to settle where they get the class from.

## Comments

23 December 2026: the first reader is changed by engine check E6-01 (branch `claude/readiness-reactive-row`): the row reads the campus study and is "unknown" for a site that the study calls a generating plant. `connection.py` is still open.
