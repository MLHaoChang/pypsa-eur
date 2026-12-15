<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 72 RAM inputs: common-cause groups and maintenance windows feed fmeca and MC

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B + UX
Blocked by: 18 (the read-only RBD view, PR A)
Size: L
Source: split from issue 18 (coordinator decision, GK B (98) ruling: a saved edit that changes no result must not ship)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The Expert editors that issue 18 listed beyond the RBD table, built together with the engine that reads them, never the editor alone:

- Common-cause groups: sidecar `adequacy_common_cause.json` (name, kind, members, beta), validated by `common_cause._check_groups`; editor in the Expert FMEA view.
- Maintenance windows: sidecar `adequacy_maintenance.json`, validated by `maintenance._masks` rules; calendar editor with the overlap hours computed as windows change.
- Engine: `fmeca` and the MC inputs read both sidecars. Run currency includes the sidecars' version or digest, so a run made before an edit reads stale (#2736).
- The xlsx criticality header reads "Criticality €/yr" (`fmeca.py` COLUMNS, `fmea_sweep_runner.py` note text, `test_adequacy_fmeca_http.py`), with GK A.

## Acceptance

- Each sidecar registered in `services/project_contents.py` with `carried_by` decided on purpose; tests that it survives a bundle round trip and Save-As.
- PUT takes the expected version and answers 409 on a mismatch; 422 with a literal `error_kind` for every validator branch; lock route-gate test per write route; a corrupt or old-schema file reads 422/409 with its own kind, never 500.
- UX layout as agreed in the issue 18 thread (UX 50): folded sections with counted summaries, "Beta (0 to below 1)", Add disabled at 10 groups with "Up to 10 groups.", ISO dates, an "Overlap" key with the hours as text, the grid scrolling in its own box with the element column fixed, Expert-only.
- Mutants run on the new service modules; survivors listed in the PR body.
