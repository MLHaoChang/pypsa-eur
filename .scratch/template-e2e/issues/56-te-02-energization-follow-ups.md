<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Energization follow-ups from te 02 (a)–(f)

Status: done
Model: claude-sonnet-5-5
Review: GK B + UX
Blocked by: none
Size: M
Type: task
Source: te 02 hand-off (#2121) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- (a) The envelope lists `set_energization_period` but admission refuses it (empty `at_grant`).
- (b) The edit card omits the plan note (MW above `p_nom`).
- (c) A viewer-refusal test with a schedule fixture.
- (d) `period_not_flat` through chat.
- (e) Issue 02 line 54 is stale.
- (f) `test_tool_fragments` stem lists per fragment (see retro-frag-1 03).

## Comments

Done: (a) `run_envelope._instances` reads an energization period's MW for the grant; (b) the card adds a note row above `p_nom`; (c) the viewer test now has a schedule, so the gate is what refuses; (d) `period_not_flat` through chat is tested; (e) line 54 of issue 02 reworded; (f) `test_tool_fragments` no longer lists every stem or an empty proxy entry per fragment.
