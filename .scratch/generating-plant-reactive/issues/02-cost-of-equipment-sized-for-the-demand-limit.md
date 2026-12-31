<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02: The investment case prices compensation of a generating plant that only the limit for demand sites asks for, without a word

Status: needs-triage

Found in the review of the finance lines of this change; the finance gatekeeper asked for it as a follow-up. Master behaves this way already.

- The campus study sizes a generating plant's compensation to the reactive limit for demand sites when the plant states no power factor. The row of the campus page says so ("Sized for the limit of demand sites, which does not apply to this site.").
- When the study buys that equipment, its cost enters the investment case like any other campus equipment. Neither the page nor the report of the investment case says that the limit it was bought for does not apply to the site.
- Only the case where nothing could be bought is worded today: the unresolved need carries `demand_limit_only`, and the page and the report then leave out "so this case understates the cost".

To decide: whether the investment case names this equipment and its cost apart (the mark would then travel with the bought rows as it does with the unresolved ones), or leaves it out of the cost with a note. Both change a figure or a sentence of the case, so the owner decides.

Likely files: `gridspine/static/campus_invest.py`, `pypsa-gui/backend/services/campus_electrical_service.py`, `pypsa-gui/backend/routers/results.py`, `pypsa-gui/backend/services/finance/case.py`, `pypsa-gui/backend/services/finance/report.py`, `pypsa-gui/frontend/src/pages/InvestmentCaseView.tsx`.
