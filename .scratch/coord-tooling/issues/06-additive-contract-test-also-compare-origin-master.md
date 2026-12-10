<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The additive contract test should compare against origin/master as well as BASE

Status: needs-triage
Review: GK B
Size: S
Source: GK B (87), the #2510 blind spot
Confidentiality: SAGC-1. Generic engineering only.

## What

`test_the_change_is_additive_against_master` compares live contracts with BASE only. A change that breaks a contract added after BASE, and already on master, passes.

## Where

`tests/test_assurance_returned_shapes.py::test_the_change_is_additive_against_master`.

## Why it matters

Comparing with `origin/master` too closes the gap #2510 slipped through. Needs the fetch from issue 04/05 so it does not skip.
