<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 84 A genset's X''d: saturated or unsaturated

Status: needs-triage
Review: GK A
Blocked by: 83
Size: S
Source: GK A (70), Q2 of the plan GO for issue 83
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

The campus holds one X''d per genset, `xd_pp`, and does not say whether it is the saturated or the unsaturated value.
Two uses ask for different ones: IEC 60909 short-circuit calculation takes the saturated value, and PSS/E's dynamic
record and RAW source impedance take the unsaturated one (SPP Model Development Procedure Manual v9.0, XSOURCE Table).

Decide whether the campus gets two inputs, or one input that states its saturation with a typical ratio (assumed) for
the other.

## Acceptance

- The short-circuit study reads the saturated value; the .dyr and the RAW read the unsaturated one.
- A campus that gives one value says which it is, and the derived one is listed as assumed.
- The sentence on the open question goes from the PSS/E pack's README (`psse_pack.ZX_NOTE`).
