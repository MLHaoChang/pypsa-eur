<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The frequency check gives every engine one response time

Status: needs-triage
Rank: C
Area: E3, control design and dynamics

The frequency check models an engine and its governor as one lag, `T_g_s`. The default is 0.5 s for every size (`gridspine/producers/campus.py`), with no source.

Found while working on e3-05. For the drafted DEGOV1 (measured on a 400 kVA set) and the default lag, half the rated load taken from no load, 4 % droop, 50 Hz:

| inertia | lowest, frequency check | lowest, drafted governor |
|---|---|---|
| 0.74 s | 47.15 Hz | 47.83 Hz |
| 1.5 s | 47.92 Hz | 47.97 Hz |
| 3 s | 48.44 Hz | 48.24 Hz |
| 6 s | 48.78 Hz | 48.41 Hz |

So 0.5 s is close at 1.5 s, on the safe side below it and not on the safe side above it. The check now says so where it changes the verdict on the lowest frequency (`governor.frequency_notes`); the default itself is unchanged.

To decide: a default that depends on the genset's inertia or size, or the governor model itself in the check.
