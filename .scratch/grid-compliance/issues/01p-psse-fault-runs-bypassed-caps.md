<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01p PSS/E fault studies on a pack with bypassed series capacitors

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

Our fault levels short a series capacitor whose `protection` is not `none` (IEC 60909-0 neglects
a series capacitor with a voltage-limiting device in parallel). The RAW and .seq are the
steady-state case: the capacitor is in, its bypass branch open unless a closed switch already
joins its buses (GK A2 ruling (a) on GC-01f slice 4). A PSS/E static fault study (`scmu`, `ascc`,
`iecs`) run on the pack as written therefore keeps -jXc in where our fault levels short it.

Today the pack lists each such capacitor's bypass branch (I, J, CKT) in its README and in
`manifest.json` (`fault_bypasses`, from `raw_writer.fault_bypasses`), and the dynamic battery
scripts close those bypasses for each fault and trip them once it is cleared. Nothing closes them
for a static fault study.

## What to build

- Automate it: either a psspy fault-study script in the pack that closes each `fault_bypasses`
  branch before the fault calculation and restores its status after, or an `.idv` that closes
  them, named in the README.
- Test it the fake-psspy way (execute the script's statements against a recording fake), as the
  battery scripts' bypass test does.
- Decide whether the dynamic scripts should model a reinsertion delay instead of reopening the
  bypass at fault clearing (assumed today, `psspy_scripts.BYPASS_CALLS`).

## Open points (GK A2, GC-01f slice 5)

- The psspy `dist_branch_close` / `dist_branch_trip` call signatures `(ibus, jbus, ckt)` are
  unverified.
- Switching a branch below THRSHZ (a zero-impedance tie, as the bypass is) in the middle of a
  dynamic run is unverified in PSS/E.
- Reinsertion at fault clearing is modelled as immediate (no reinsertion delay).
