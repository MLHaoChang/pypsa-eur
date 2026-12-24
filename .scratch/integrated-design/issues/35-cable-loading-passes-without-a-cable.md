<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 35 Cable loading reads "pass" on a site without a cable

Status: needs-triage
Size: S
Review: GK GridSpine, UX
Found by UX, 22 December 2026, in the pictures of issue 24's second PR. Older than that PR.

After an investing run, the compliance table says "Cable loading: PASS" with the detail "no cable" on a site that has none. Nothing was checked, so it should read as not applicable.

**Cause.** `gridspine/static/campus_invest.py` starts the `cable_loading` row with the status "pass" and keeps it when the load flow has no cable.

**To do.** Give the row a status that means not applicable, or leave it out. Every reader of the status takes part: the compliance table, "After the run", the report and the chat.
