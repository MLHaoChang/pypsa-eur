<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01g Harmonic-scan UI shows a series resonance as such

Status: ready-for-agent
Model: claude-opus-5-5
Review: UX
Blocked by: GC-01e (PR #2271)
Size: S
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: no (UI only)

## Why

GC-01e adds resonance rows of `kind` `series` to `campus_harmonic_resonance.csv` when a series
capacitor sits in the PoC's network: a |Z| minimum, its value in `z_peak_ohm`, judged like a peak.
`CampusHarmonicScanSection.tsx` already counts them in its hint ("n resonances · m inside the
clearance") and colours a flagged one amber, so a series resonance on a characteristic order no
longer reads as "no resonance found". But the section still calls every row a parallel resonance
(the header comment, "No parallel resonance up to h …", the dot legend), and `HarmonicResonance` in
`api/campusElectrical.ts` has no `kind`.

## What to build

Add `kind` (`parallel` | `series`) to `HarmonicResonance`, show it on each row (e.g. "series · |Z| min"),
and word the empty state and legend for both kinds. Show the row's `note`, which names the
capacitor(s).
