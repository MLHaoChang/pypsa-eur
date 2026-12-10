<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A recorded-numbers test skips silently in shallow clones

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Size: S
Source: coord-tooling backlog (coordinator), sibling of 04
Confidentiality: SAGC-1. Generic engineering only.

## What

`test_u2_pre_numbers_recorded.py` skips when the recorded commit is not in the clone, so CI and `premerge.sh` (shallow) never run it.

## Where

`pypsa-gui/backend/tests/test_u2_pre_numbers_recorded.py:167` (`pytest.skip(... shallow checkout)`).

## Why it matters

Same failure mode as issue 04: a check that cannot run reads as green.

Done when the test fetches the commit or fails (not skips) when `CI` is set.
