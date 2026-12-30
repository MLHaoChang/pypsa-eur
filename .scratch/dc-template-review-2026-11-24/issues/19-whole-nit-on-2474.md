<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Nit: `_whole` in #2474

Status: needs-triage; not confirmed (checked 2026-12-30): A small code-tidiness remark from a review is not recorded, so it cannot be checked.
Review: GK B
Size: XS
Source: coordinator backlog, review of #2474
Confidentiality: SAGC-1. Generic engineering only.

## What

A small review nit on the `_whole` helper added in #2474 (not blocking). Re-read the PR review thread for the exact wording before fixing.

## Where

`grep -rn "def _whole" pypsa-gui/backend`.

## Why it matters

Cosmetic; fold into the next change that touches the file.
