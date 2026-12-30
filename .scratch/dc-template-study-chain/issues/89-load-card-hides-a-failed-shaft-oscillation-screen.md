<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 89 The load profile card does not say that the grid study's shaft-oscillation screen failed

Status: needs-triage
Source: review of #3489 (gatekeeper of gridspine, 29 Dec 2026)

## Problem

When the grid study's SSTI screen fails, it leaves `ssti_screens_error.json` and no bands. The study step and the sizing loop then say that the limits could not be worked out (`torsional_bands.read_judged`). The load profile card shows only the stored run's own rows, so it says nothing about shaft oscillation, as if the grid study gave no limits.

## Acceptance criteria

- [ ] With the error file there, the card says that the shaft-oscillation limits could not be worked out in the grid study, and to run it again. The words are those of the study step.
- [ ] Without a grid study the card stays silent, as now.
- [ ] The run's fingerprint does not change (`read_bands` stays as it is).
