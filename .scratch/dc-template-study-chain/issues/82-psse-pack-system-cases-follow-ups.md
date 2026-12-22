<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 82 PSS/E pack system cases: grid impedance and direct-caller checks

Status: needs-triage
Review: GK A
Blocked by: none (item 1 blocks issue 47 PR 3)
Size: S
Source: reviews of issue 47 PR 2 (#3062): GK A (68), the second pass and Security (6)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

1. **The system scripts run on the RAW's grid impedance, not the campus's.** `write_raw` writes ZX = 0.15 pu for every
   machine, which for the grid is 667 MVA; the test campus states 2000 to 3000 MVA. PR 2 lists this as assumed. The
   scripts should set the grid's impedance as the battery's do (`machine_chng_2` on the grid machine). GK A decides
   which Sk a case uses (minimum, maximum, or a field of the case). **Needed before issue 47 PR 3** makes the cases
   reachable.
2. **A genset's ZX is 0.15 pu too, whatever its X''d.** The `.dyr` GENSAL record has the campus's X''d. Decide whether
   `write_raw` should write X''d; that moves golden bytes.
3. **Impedances and base kV are not compared between a dispatch point and the pack** in a direct `write_psse_pack`
   call. A NaN impedance is written as `nan`; refuse it in `write_raw`, since the pack's own RAW has the same gap.
4. **The hour-dependent `.dyr` check** (`campus_bundle._refuse_hour_records`) does not run for a direct
   `write_psse_pack` caller.
5. **A direct caller's dispatch point with a shunt switched in** (`step` > 0) is accepted, and the RAW holds no shunt.
6. **A pack written without a plant cannot be read back**: its manifest has no `contract_version`, so `read_manifest`
   refuses it, system cases included.

Read-back gaps to close before any route accepts a pack from a user (Security (6)):

7. `system_cases.json` or `manifest.json` nested very deep stops the read with a plain `RecursionError`; catch it
   beside `ValueError`.
8. A version 1 EMT pack's listed files are not checked, so one that states `system_cases` stops with
   `FileNotFoundError` when `system_cases.json` is missing, and is read through a link that leaves the pack.
   Refuse the keys there, or check that one file.
9. A wrong `chain_fingerprint` is quoted whole in the refusal; cut it.

## Conditions for issue 47 PR 3

- GK A (68): it goes through `export_campus_bundle`, never `write_psse_pack` directly, unless items 3 and 4 are done first.
- GK A (68): the hour or window of a playback series is the dispatch point's own (D4), and the manifest states it.
- Security (6): the plan says who may build the cases, how many cases and dispatch points one request may ask for, and
  which project the series comes from. Security asks to see that plan.
