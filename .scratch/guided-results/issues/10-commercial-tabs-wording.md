<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 Commercial & finance tabs: pill, amounts and contract directions

Status: needs-triage
Source: live walk of guided-results 08 and the UX review of #2537 (2026-12-10).

- The group header pill reads "Investment case not run yet" while the Participants and money-flow figures of the same group are shown.
- The Export amount shows "€ 16 m" (two significant figures) beside exact volumes; show more digits or the exact figure.
- Contracts & revenue: a negative PPA wind amount on an "Offtaker → IPP" row leaves the direction ambiguous; show the payer and payee the sign implies, or a plain sentence.
- Negative amounts print "-€ 549 k" with a hyphen; use the minus sign "−€".
- The Export row's parties show "—" though the market pays the IPP; name them.
