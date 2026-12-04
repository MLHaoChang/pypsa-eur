<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46b Power-quality check: route and surfaces

Status: needs-triage
Model: claude-opus-5-5
Model tier: opus
Review: GK B (route), UX (surfaces)
Blocked by: 46, open PR #2361 (holds `routers/study_chain.py`)
Size: S
Wave: W2
Source: issue 46, GK A plan verdict Q2 (2026-12-04)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Serve `services/study_chain/pq_check.check` to the app and show it.

- A read route under the study chain, through `ctx_read`: the project's emission set (template default or user-supplied spectra), its stored issue-06 windows (`dc_hires_load.load_windows`, stale windows refused), the study basis and the PoC's S_k, voltage, X/R and stated maximum demand.
- The check's data gaps join the chain's data-gap rows (`study_chain/data_gaps.py`).
- The stage record pins `criteria_judged` and the check's `fingerprint`.

## Acceptance

- The route returns the check for the template project without user input; no network write (test)
- A changed spectrum, window set or basis limit marks the stored result out of date
- Guided and Expert agree on the verdict and the worst limit

## Guided / Expert surfaces

- Guided: "Power quality at the connection" card, pass, fail or incomplete with the worst limit, and "indicative (demo spectra)" when it rests on demo spectra
- Expert: emission table (with per-unit spectrum entry), limits with their sources, margins, flicker intervals and data gaps
