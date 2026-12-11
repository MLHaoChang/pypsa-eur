<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Data-centre wording sweep: follow-up

Status: ready-for-agent
Type: enhancement
Parent: `10-dc-wording.md`

Left open after PRs #2600 (backend words) and the frontend-words PR. Each needs a signal the frontend does not have yet or touches a file another session holds.

- Grid checks "Dips and restarts" in DC words (IT load, not process units or tonnes): `CampusDipsRestartSection.tsx` has no data-centre flag; needs the backend to send the project kind with `dips_restart`.
- Readiness rows show only the selected grid code's references (TRGC numbers appear under RfG/DCC): `grid_readiness.py` requirement names `_SSTI_REQ`, `_PLANNING_REQ`; needs the profile id in the name builder.
- One word for "bundle" (stress / scenario / hand-off) and "critical share" (`DcSetupFields.tsx` held by DC 13 S2b; `EnvelopeSection.tsx`); PUE stays "PUE at design" (agreed with DC 13 S2b).
- Fixed-notation numbers (`results/asset/format.ts:40`), "Pickup blocks" fold after 5, help lines for "Calculation steps" and the §8 "Also set" fields.
- Template description vs IT default vs §4 peak, tour counter "1/9" vs 10 sections, "Next: Goal" vs "Continue anyway".
- List: depreciation labels with raw asset ids, FMEA engine terms (`eh_stages.py`, held by te 42+12), formula hints (#2544), tax-equity share-bound messages, front x axis at zero EUE, `not_established` raw key.
- Intent comparison names the gensets, not the fuel; a fuel-specific word needs the template's fuel from the backend.
- Guided Grid plan tile shows two "Not run yet" pills after Run grid checks (UX nit from DC COH 04+19).
