<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01b The front's chat answer in the panel's terms

Status: needs-triage
Review: GK B + UX
Blocked by: 01a (PR #2462)
Size: S
Source: UX 42 on PR #2462 (UX OK @19fdff37).
Severity: minor

## Problem

In the chat answer about the cost, reliability and CO₂ front, the model writes "CO₂ cap", "ENS target" and "sampled-outage LOLE". The panel says "CO₂ limit" and uses plain reliability words.

## Ask

Steer the model to the panel's terms through `get_multi_objective_front`'s return (its headers and words) or the tool descriptions in `harness/catalogue_tools/multi_objective_front.py`, then pin those terms in a test.
