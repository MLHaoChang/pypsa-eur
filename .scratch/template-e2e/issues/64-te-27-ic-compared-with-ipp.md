<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 64 — Investment case "Compared with" line: a "; " and an energy bill for a plant with no load

Status: done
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

UX (46) plan GO 2026-12-12: "Compared with: no plant." and the de-chained "…Existing equipment runs as it did and
is not re-planned." are fine. The Expert before-run line is in scope: for a no-load plant "…paying for its energy as
it does today" is false (rule: words true in every case that reaches them). Shots: Renewables IPP, Guided and
Expert, before and after the case runs, plus one load template after the run to show the line unchanged there.

GK B (94) plan GO 2026-12-12, with N1–N6 (verbatim):

Open point: Option A (flag both branches), with one truthfulness rule. Analytic removes the owner's assets, so on a no-load site it reads "no plant". The site_today baseline keeps existing assets. So on a no-load site_today case, read "no plant" only when the baseline keeps no supply asset. When it keeps one (baseline.plan.removed leaves existing generation or storage), read "the existing equipment only", the issue's other wording, since "no plant" would misstate a counterfactual that still earns. TRIAGE-1201's "no plant" covers the case with nothing kept. If you read the owner as wanting "no plant" even then, send it to the coordinator as an owner question instead of choosing.

N1. Same test both sides: the backend flag and the frontend `no_load` use one definition. Test it on every shipped template, so the backend flag equals the registry's no_load and Expert/Guided agree.
N2. Inert to digests: say where result.flags feed (IC digest, staleness, assurance evidence or replay, the sealed report record). Test that an IC stored before the change neither reads stale nor changes digest, and that the network fingerprint does not move.
N3. Stored records: words render at display from the flag or kind (SEALED-TEXT-1, FROZEN-TEXT-KEYED-1). No stored fixture or report bytes are edited (MASTER-FIXTURE-IMMUTABLE-1). A report stored before the flag still renders, via registry no_load in the frontend. Test with a pre-change payload.
N4. flag_text for the new flag(s) is explicit, either a note or deliberately None, and tested. Add the projectFlagKeys `stated` entry plus the smoke exemption, and test that a no_plant flag without `no_plant` served is still caught.
N5. Workbook "Compared with" row, reports/chapters and panel give the same sentence, with no "; ". Pin the wording once and assert all three against it. Run test_report_chapters at the head (GK B (87)).
N6. Mutants: one per added branch (empty-loads test, both basis branches, the kept-assets split, BASIS_TEXT selection, the frontend comparedLine branches). Mutate each call site and list any survivors in the body.

GK B (94) on the N1 plan point, 2026-12-12: Option A accepted (the engine's rule is "the network has no Load"; the
registry's generation_only gate is a flow-scope rule). N1 narrowed to "agree on every shipped template", pinned by
the template test. The before-run line for no-load projects the registry does not call no-load is follow-up issue 80 (renumbered: te 55 filed another 79 first).
N2 golden: finance_case_hash of a master-built case (with and without existing flags) is byte-identical at the head.

Done 2026-12-12 (branch `claude/te-64-ic-compared-no-plant`): "Compared with: no plant." / "Compared with: the
existing equipment only." in the panel (Guided and Expert), the workbook and the report chapter, from one pin
(`frontend/src/pages/results/investment/comparedWith.json`); no "; ". Shots: `shots/64-guided-compared.small.png`,
`64-expert-compared.small.png`, `64-guided-before.small.png`, `64-expert-before.small.png`,
`64-load-expert-after.small.png`.
