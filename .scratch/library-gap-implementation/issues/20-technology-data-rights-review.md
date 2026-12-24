<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-20: Rights review of the technology-data rows the defaults pack ships (LG01-R1)

Status: done (#2882, #2890; 25 rows cleared by LG20-CLEAR, 79 stay a gap until DEA answers the owner)
Type: research
Priority: P2
Group: Shared
Blocked by: 01
Model tier: sonnet
Size: S
Gated: no
Review: GK B
Source: owner decision LG01-R1 (2026-12-18, option a), from LG-01's reconciliation item `LG01-R1` in `.scratch/library-gap-implementation/register/source-consumer-register.json`.

## Why

The defaults pack (`pypsa-gui/backend/services/library/defaults_pack/loader.py::class PackValue`) seeds a new study's assumptions ledger from PyPSA technology-data v0.14.0 rows. The LG-01 register lists `TECHNOLOGY-DATA` as `shipped_rights_gap`: no owner clearance under its id or aliases, rights stated as `mixed_input_rights`. The owner chose to review the shipped rows first, then record a dated clearance limited to them. No values change meanwhile.

## Steps

1. List the technology-data rows the defaults pack actually ships (row keys, the pack file they live in, and which are flagged illustrative).
2. For each row, name its upstream source as technology-data cites it, and that source's licence or reuse terms (the technology-data repository's own licence, plus each underlying source's terms where technology-data passes them through). Use primary sources only; quote the licence text's name and URL, and the date you checked it.
3. Write the findings as a table in `.scratch/library-gap-implementation/register/technology-data-rights-review.md`: row, upstream source, licence/terms, redistribution allowed (yes / no / unclear), evidence URL.
4. Propose the clearance text for the owner: the rows it covers, the licence(s) it rests on, any attribution the app must show, and the rows to exclude or mark assumed because their terms are unclear. Send it to the coordinator as 2–4 options; the owner records the dated clearance.
5. Once recorded, rebuild the register (`build_register.py`; README has the command, `--check` for drift) so `LG01-R1` clears.

## Acceptance

- Every shipped technology-data row appears in the review table with a source and its terms, or is named as unclear.
- No value, pack file or code changes in this ticket.
- The owner question goes to the coordinator with the proposed clearance text.
