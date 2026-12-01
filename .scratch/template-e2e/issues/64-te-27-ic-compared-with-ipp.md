<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 64 — Investment case "Compared with" line: a "; " and an energy bill for a plant with no load

Status: ready-for-agent
Model: claude-opus-5-5
Review: UX + GK B
Blocked by: none
Size: S
Source: UX 35's review of #2158 (template-e2e 27), follow-up, not blocking.
Severity: wording
Journey fit: results for a generation-only site (Renewables IPP).

## What

After the investment case runs, its panel reads "Compared with: the same site's energy bill and connection costs
without the owner's new equipment. Existing equipment runs as it did; it is not re-planned." (shot
`.scratch/template-e2e/shots/27/27-s10-after-both.small.png`).

- A plant with no load has no energy bill: the counterfactual reads oddly for an IPP.
- "; " joins two sentences.

The words come from the investment-case engine's counterfactual description (`comparedLine` in
`frontend/src/pages/results/investment/investmentCaseNeeds.ts` and the report it reads).

## Acceptance

- On a no-load plant (the registry's `no_load`), the line names that plant's own counterfactual (no plant, or
  the existing equipment only) without an energy bill; GK to rule which.
- No "; " in the sentence.
- Expert and Guided show the same words.

## Comments

Triage 2026-12-01: Owner decision TRIAGE-1201: the no-load plant is compared with "no plant".
