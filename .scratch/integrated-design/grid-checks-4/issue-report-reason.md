<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The report's grid readiness table shows a verdict without its reason

Status: needs-triage

Asked for by UX in its review of #3115.

On the page, a readiness row that is not judged says why, for example: "Not judged: the connection to the grid is normally open, and the outage check does not run on the island load flow yet." In the report the same row shows only its verdict. `grid_readiness_payload` in `pypsa-gui/backend/services/reports/chapters.py` does not copy the row's `note`, so `grid_readiness_table` cannot show it. This holds for every row, not only for the outage check.

Wanted: a reader of the report sees why a row is unknown. To settle with UX: a note column, or one sentence per unknown row under the table (`grid_readiness_disclosures` already writes such sentences).

A saved report keeps what it was saved with; a payload without the note must still render.

## Comments
