<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-17: the load-shape flags and the hours at the import limit leave out the cap of a connection agreement

Status: needs-triage

**What is wrong.** `import_limit` in `services/results/load_shape.py` takes the solved size, `p_max_pu` and the connection schedule. The week view and `site-import/1` (`harness/site_import_calculations.py`) both use it. It does not take the cap of a connection agreement: a non-firm cap, or a connection that is not yet available. Those caps are undone after the solve, so the network alone does not show them. An hour held at such a cap is therefore not flagged and not counted.

By reading, not run.

**Possible fix.** Take the cap as the finance case does: `finance_case._import_capacity` with `connection.agreement_import_cap_mw`.

Found by GK A2 (14) in the review of #3099, 22 December 2026; not part of that PR.
