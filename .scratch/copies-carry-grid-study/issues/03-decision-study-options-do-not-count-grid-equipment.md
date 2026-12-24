<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 (B) A decision study's options do not count grid equipment, and do not say so

Status: needs-info
Area: decision studies, scenario bundles
Question for: the finance gatekeeper and the coordinator

An option of a decision study writes another network, or other assumptions, over a copy of the base. It takes no grid study (`services/study/forks.py`, pinned by a test), because the base's equipment is not the option's. Its figures therefore leave the grid equipment out, while the base's investment case may count it. Nothing says so.

**To decide.** Say it beside the comparison, or run the grid checks per option.
