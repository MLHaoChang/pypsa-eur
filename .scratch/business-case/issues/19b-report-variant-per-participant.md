<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19b Report variant: one report per participant (K9 / C4)

Status: done (#2873, merged b878b93d4): Hand-off > Reports offers "One report per participant" and the chat `generate_report` `variant` accepts `per_participant` with `participant`; `list_report_variants` lists the participants.
Split from: 19-report-variants.md (options 1 merged: top N by NPV, greatest IRR, #2148 plus the chat slice).
Design: `.scratch/project-workflow/commercial-finance.md` §7 row K9.

## Problem

Reports come in one form per project; a report per participant is not built.

## Acceptance criteria

- [x] Hand-off › Reports offers one report per participant once the party board exists, and the chat report tool's `variant` accepts it (add the value to `services/study/option_ranking.py` or its successor and to `list_report_variants`).

**2026-12-18 audit (before the PR; closed by it).** Blocker `site-commercial-ux/04` is partly built (`PartyBoard.tsx`, K7b #2801), so "unbuilt" in the Status is stale. Missing: Hand-off > Reports offering one report per participant, with `variant` accepted in `option_ranking.py` and `list_report_variants`.
