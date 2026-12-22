<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 82 PSS/E pack system cases: direct-caller and read-back checks

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Source: reviews of issue 47 PR 2 (#3062): GK A (68), the second pass and Security (6)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

1. **Impedances and base kV are not compared between a dispatch point and the pack** in a direct `write_psse_pack`
   call. A NaN impedance is written as `nan`; refuse it in `write_raw`, since the pack's own RAW has the same gap.
2. **The hour-dependent `.dyr` check** (`campus_bundle._refuse_hour_records`) does not run for a direct
   `write_psse_pack` caller.
3. **A direct caller's dispatch point with a shunt switched in** (`step` > 0) is accepted, and the RAW holds no shunt.
4. **A pack written without a plant cannot be read back**: its manifest has no `contract_version`, so `read_manifest`
   refuses it, system cases included.

Read-back gaps to close before any route accepts a pack from a user (Security (6)). 5 to 8 are done in issue 47 PR 3;
8 has a limit, in `_refuse_stripped`: a pack stripped of its system files too reads as one that never had any.

5. `system_cases.json` or `manifest.json` nested very deep stops the read with a plain `RecursionError`; catch it
   beside `ValueError`.
6. A version 1 EMT pack's listed files are not checked, so one that states `system_cases` stops with
   `FileNotFoundError` when `system_cases.json` is missing, and is read through a link that leaves the pack.
   Refuse the keys there, or check that one file.
7. A wrong `chain_fingerprint` is quoted whole in the refusal; cut it.
8. Removing `system_cases`, `dispatch_points` and the `system_cases.json` entry from the manifest together is still
   accepted.

Grid source, from the second pass and Security (7) on #3062. 9 and 10 are done in issue 47 PR 3:

9. `grid_source` gives a NaN impedance for an extremely small short-circuit power (1e-320 MVA). Refuse an impedance
   that is not finite.
10. No test covers an in-service grid source on a bus that is out of service.

## Conditions for issue 47 PR 3

- GK A (69): no system case becomes reachable until issue 83 (genset ZX = X''d) is merged.
- GK A (68): it goes through `export_campus_bundle`, never `write_psse_pack` directly, unless items 1 and 2 are done first.
- GK A (68): the hour or window of a playback series is the dispatch point's own (D4), and the manifest states it.
- Security (6): the plan says who may build the cases, how many cases and dispatch points one request may ask for, and
  which project the series comes from. Security asks to see that plan.
