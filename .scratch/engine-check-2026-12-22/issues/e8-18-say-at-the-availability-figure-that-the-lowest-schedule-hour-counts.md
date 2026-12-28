<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-18: say at the availability figure that the lowest hour of the connection schedule counts

Status: needs-triage

**What is missing.** Since #3099 the critical-load availability of a single-period project counts the grid connection at the lowest hour of its connection schedule, for the whole year. One closed hour counts as no connection at all. Only the release note says so.

**Wanted.** One line at the figure, for a project with a connection schedule: "Takes the lowest hour of the connection schedule for the whole year, which is on the safe side."

**To settle first.** Where the figure shows: the RAM stage, the mix comparison and the report. In a project with investment periods it is the lowest hour of each period, so the sentence needs its own wording there.

Asked for by UX (68) in the review of #3099, 22 December 2026; not needed for that merge.
