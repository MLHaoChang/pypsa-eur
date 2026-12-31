<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 A genset from a tank burns more at part load than the check counts

Status: needs-triage

The fuel check (E4-19) counts each genset that is a Link at the one efficiency
entered for it. A real genset burns more per MWh at part load, so the hours on
the page are too many where the gensets run far below their rating. The page
says "part load is not counted".

The fuel curves of the project belong to Generators only. A genset with a curve
and no tank stays "not checked". Issue 17 (fuel store) gives such a genset a
tank; the curve can then set the need.
