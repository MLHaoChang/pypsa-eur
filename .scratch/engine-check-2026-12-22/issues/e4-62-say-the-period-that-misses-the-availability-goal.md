<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-62 A missed availability goal is not said when another period has no diagram

Status: ready-for-agent
Rank: B (wording of a verdict; such a plan is not recommended today either)
Review: GK A2 + second pass + UX
Blocked by: #3359
Builder: umu8HVeYLgwxhyGRNU, one PR with E4-61
Source: GK A2 on #3359, 25 December 2026

## Problem

When one period has no reliability diagram and another period misses the availability goal, the plan reads "no availability".

## Wanted

It reads "missed, in <period>", and names the period without a diagram as not judged.
