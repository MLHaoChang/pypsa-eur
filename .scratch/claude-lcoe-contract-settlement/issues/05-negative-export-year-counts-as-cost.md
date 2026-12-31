<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 · A year whose export earns less than nothing counts as a cost of the plant

Status: needs-triage

Found while building 01; the finance reviewer asked for this ticket.

`engine._asset_costs` and `study_chain/lifecycle_cost.py` add the negative part of an export line. When the market price is so low that a whole year's export revenue is negative, that loss is lost revenue, not a cost of making power. It raises the LCOE, as the losing PPA did.

An export line mixes two things: the market revenue, and a feed-in or injection charge, which is a cost. The fix has to keep the charge a cost.

Seen in no template: a year's export revenue is positive in all nine.
