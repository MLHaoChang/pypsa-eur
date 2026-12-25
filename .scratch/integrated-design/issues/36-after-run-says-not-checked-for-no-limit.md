<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 36 "After the run" says "not checked" where the grid code sets no limit

Status: needs-triage
Size: S
Review: UX
Found by UX, 22 December 2026, in the pictures of issue 24's second PR. Older than that PR.

For "Reactive power band against active power at the PCC" and "Minimum power factor at the PCC", the compliance table says NO LIMIT. The list "After the run: grid checks at the connection point" says "not checked" for the same two rows.

**Cause.** `pypsa-gui/frontend/src/components/gridReadiness/AfterRunChecks.tsx` words the bare status, which is "unknown" for both cases. The compliance table also reads why.

**To do.** The list says "no limit" for these rows, from the same function as the table.
