<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-20 The integrated run's reactive rows count every template load with 0 Mvar

Status: needs-info (GK GridSpine)
Rank: open, GK GridSpine
Found by: the builder of E6-18 (session_01G7qCujS1pzRwQcdFrePppF), 2026-12-24

No load in any of the nine templates has a reactive demand (`q_set` is 0 everywhere), so the sizing rows for reactive power count 0 Mvar for loads. The project's own load flow already uses an assumed power factor for such loads and shows it (LOAD-PF-2).

**Do:** use the same value from the same function as the project's load flow, marked as assumed (SOURCE-FLAG-1), and name it in the check's note. Never a silent 0. All nine templates before and after.
