<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-05: sources for the campus asset library's electrical fields

Ticket: [LG-05](../issues/05-grid-technical-reference-gaps.md). Master inspected: `8628de3d`, 2026-12-18.
Library: `gridspine/templates/data/campus_assets.yaml`, sha256 `2608e39b…6b587`, unchanged by this record.
Rules applied: the [research protocol](../research-protocol.md), C4 (exact edition, hash of inspected bytes, row/cell), owner decision LG01-R1 (cite only sources whose licence permits use) and GK A G05-1..G05-4.

## Result

No electrical field can be replaced today. Every field in the map below stays `source: assumed`. LG-05-03 (H2 220/110 kV) was closed earlier by #1173 and #1500.

## Field/source map

| Class | Fields | Candidate | Verdict | Why |
|---|---|---|---|---|
| Transformers (34) | vk, vkr, pfe, i0 | SimBench type data (TransformerType sR, vmImp, pCu, pFe, iNoLoad) | NEEDS INFO | Licence ODbL 1.0 / DbCL 1.0, with no owner clearance. The basis (MVA/kV base, tap, frequency: G05-1) is unverified, because the documentation PDF v1.1.0 exceeded the fetch limit and v1.0.1 returns 404. Owner question sent to the coordinator (GK A B5). |
| Transformers | vk | IEC 60076-5 Table 1 | NO GO | A minimum short-circuit impedance by rating band is a bound, not a unit's value. Also a paid standard. |
| Transformers | vkr, pfe | EU 548/2014 as amended by 2019/1783 (PEI, Tier 2) | NO GO | The PEI bounds a combination of losses and gives no value. The library already checks Tier 2 PEI for the 220/110 kV units. |
| Transformers, cables | all | pandapower standard types | NO GO | The BSD-3 licence covers code; the protocol says a repository does not establish data rights. No temperature, geometry or base is stated. |
| Cables (12) | x, c, max_i | SimBench LineType (x, b, iMax) | NEEDS INFO | Same licence question. Laying geometry and the ampacity installation basis (G05-2) are unverified. |
| Cables (12) | r | IEC 60228, class 2 Al, maximum DC resistance at 20 °C | Known gap, not admitted | The values match it (0.320, 0.206, 0.125; 0.078 is 0.0778 rounded), but load flow and losses use them as the operating AC resistance. See "Open defect" below. Also a paid standard (no C4 hash). |
| Switchgear (13) | ik, ip | IEC 62271-1:2017 §5.6 (Ik from the R10 series, IEC 60059), §5.7 (Ip = 2.5·Ik at 50 Hz, 2.6 at 60 Hz) | Out of scope (G05-3) | The standard is paid, so there are no inspected bytes and no C4 admission. No engine reads `ip_rated_ka`: `campus_sc.judge` derives the peak as `PEAK_FACTOR[f_hz]·ik`, so a 60 Hz study is right without the stored 50 Hz peak. Tests pin ik ∈ {25, 31.5, 40} and ip = 2.5·ik. |
| Switchgear, cables, compensation | vn_kv, cross_section_mm2, q_mvar, steps, hv/lv_kv, s_mva | — | Not a source question | These define the catalogue entry (a design choice), not a measured property. They stay `assumed`. |
| STATCOMs (9) | every field, capex included | — | NO GO | No public, licensed record. C2: no money value was touched, so no money year is needed. |

## Rights evidence

- SimBench: `LICENSE` in `github.com/e2nIEE/simbench` (branch `develop`): "The database called SimBench is made available under the Open Database License: http://opendatacommons.org/licenses/odbl/1.0/." and "Any rights in individual contents of the database are licensed under the Database Contents License". The code is BSD-3-Clause. ODbL share-alike may apply to a defaults pack derived from it. No bytes were hashed: the data was not inspected, so it stays research-only.
- IEC 60228, 60076-5, 62271-1 and 60059: paid standards. Nothing was purchased (protocol: no paid data), so no edition hash exists.

## Open defect (GK A B2)

Load flow and losses use `r_ohm_per_km`, the IEC 60228 DC resistance at 20 °C, as the operating AC resistance. For aluminium at 90 °C, R is about 1 + 0.00403·70 ≈ 1.28 times that, before skin and proximity effects, so cable losses are about 22 % low (more once skin and proximity effects are counted). Voltage drop is low by less, since only the R·P term of ΔV ≈ (R·P + X·Q)/V changes; how much depends on X/R and power factor. The short-circuit paths (`island_sc.py`, `island_sc_seq.py`) use the same R, and 20 °C is the IEC 60909 basis for maximum Ik, so the conversion must not raise R there. The guard is `test_cable_r_is_still_the_iec60228_dc20_value_known_gap`. The follow-up PR states the basis and converts it; that changes values, so it needs a new pack version and its plan goes to GK A first.

## Acceptance tests

`tests/gridspine/test_campus_assets_lg05.py`. These are characterisation tests: they pin current behaviour, so they passed on first run. A mutation of `PEAK_FACTOR[60]` to 2.5 fails the LG-05-02 test.

| ID | State |
|---|---|
| LG-05-01 | Planned, not executed: no impedance was admitted, so there is no base to convert. |
| LG-05-02 | Partly executed. Frequency half: a 60 Hz judgement follows 2.6·ik, and the stored peak does not change a choice. Cable-temperature half: open as GK A B2 (the 20 °C value is still reused; the guard test pins that). |
| LG-05-03 | Done earlier (#1173, #1500). |
| LG-05-04 | Executed: every electrical field stays `assumed`, and the literature counts are pinned. |
| LG-05-05 | Planned, not executed: no subset was applied. |
