<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08i Gensets on buses fused by a closed switch still share one K_G

Status: needs-triage
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: S
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `gridspine/static/island_sc.py`, `tests/gridspine/test_island_sc.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

Found in the GK review of GC-08f (#2321). `island_sc.fold_k_g_on_shared_buses` groups gens by pandapower bus
index, but pandapower fuses buses joined by a closed bus-bus switch (for example a series-capacitor bypass from
`series_caps.bypass_for_faults`) into one ppc bus, which then takes one K_G. Gensets on two such buses are not
folded: about -0.45 % in a reviewer repro, the unsafe side.

## What to build

Group the fold on the switch-fused bus (the buses pandapower merges for the short-circuit calculation), or
refuse that case by name. Nits from the same review: a campus case with a different cos phi per genset, an
x''d < 0 refusal case, and a NaN / negative `rdss_ohm` check on a shared bus.

## Done when

- A test pins two gensets of different x''d on two buses joined by a closed bus-bus switch against the hand
  IEC 60909 sum of admittances, in both unit orders (or pins the refusal).
- The three nits each have a test.
