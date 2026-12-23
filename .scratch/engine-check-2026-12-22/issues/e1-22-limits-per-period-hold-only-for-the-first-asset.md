<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-22 · Limits per period hold only for the first asset of a kind

Status: ready-for-agent

Rank A. Found while building E1-21.

**What happened.** An asset with size limits per period is solved as one asset per period, and its own size is switched off. `vintage_service.apply_vintage_bounds` read the table of a kind once. Adding the stages of the first asset replaces that table, so the switch for the second asset of the same kind was written to the old copy and lost. The solve then sized the second asset itself as well, up to its own maximum. Two generators with at most 10 MW each in 2030 built 90 MW of the second one, shown as its 2030 stage, and the solve read "optimal".

**Fix.** The table is read again for each asset. After each solve the stored size of every period is compared with its limits; a size outside them, or limits that were not applied, end the run as an error that names the asset, the period and the limits.

**Which stored plans change.** Projects with periods and two or more generators, links, storage units or stores of one kind with such limits. Their plans read out of date. Lines and transformers have no stages. No shipped template uses limits per period.

**Left for later.** `_capture_and_drop_vintages` recovers a size from the dispatch when the stored size is too small. The cases its comments describe fit this bug. Removing it needs its own check.
