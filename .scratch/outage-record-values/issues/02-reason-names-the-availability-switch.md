<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The outage-data record does not name the switch that sets the rate to 0

Status: needs-triage
Review: UX

An asset can say that its availability profile already holds its outages
(`p_max_pu_includes_outages`). The study then uses an outage rate of 0. The record
says "The recorded outage rate (4 %) is not the one the study uses (0 %)", which reads
like a mistake in the data.

Wanted: the reason names the switch, and an asset whose record is right apart from it
is not listed as drifted. Code: `provenance_report` in
`pypsa-gui/backend/services/adequacy/asset_health.py`; test with one such asset.

## Comments

A repair time typed on such an asset has no effect either (the rate is 0), but the
record still counts it as used, so the study report's gap says that every reliability
number rests on it (found in the review of E4-30).
