<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-22 · Limits per period hold only for the first asset of a kind

Status: done (#3201); merged 2026-12-24, checked against master 2026-12-30

Rank A. Found while building E1-21.

**What happened.** An asset with size limits per period is solved as one asset per period, and its own size is switched off. `vintage_service.apply_vintage_bounds` read the table of a kind once. Adding the stages of the first asset replaces that table, so the switch for the second asset of the same kind was written to the old copy and lost. The solve then sized the second asset itself as well, up to its own maximum. Two generators with at most 10 MW each in 2030 built 90 MW of the second one, shown as its 2030 stage, and the solve read "optimal".

**Fix.** The table is read again for each asset. After each solve the stored size of every period is compared with its limits; a size outside them, or limits that were not applied, end the run as an error that names the asset, the period and the limits.

**Which stored plans change.** Projects with periods and two or more generators, links, storage units or stores of one kind with such limits. Their plans read out of date. Lines and transformers have no stages. No shipped template uses limits per period.

**Also fixed: a size already there stored as newly built.** After a solve, `_capture_and_drop_vintages` topped up the first period from what the asset delivered. With 60 MW there and nothing built it stored 60 MW built in 2030 and 120 MW in all. The cases its comments describe were this bug, so the top-up is removed. Projects with one such asset that has a size already read out of date too, also where its own growth is switched off.

**Left for later.** E1-23: the report of a decision study compares only its options' inputs. No rule reaches them today, because they are always one flat year. E1-24: limits saved only for a year outside the horizon switch the asset's growth off without a word.
