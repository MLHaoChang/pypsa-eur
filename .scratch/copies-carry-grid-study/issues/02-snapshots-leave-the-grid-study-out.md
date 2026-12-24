<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 (C) A saved snapshot leaves the grid study out

Status: needs-triage
Area: snapshots

Restoring an older version puts the network back but not the campus file, the settings or the run. The study then reads out of date (tested in `tests/test_campus_copy.py`), so nothing wrong is counted, but values the user typed in the campus file since the saved snapshot stay, and the older ones are not brought back.

**To decide.** Whether a restore brings back the campus file and its run together, and what happens to a newer run.
