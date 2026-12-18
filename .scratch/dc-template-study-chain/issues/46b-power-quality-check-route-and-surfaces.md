<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46b Power-quality check: route and surfaces

Status: done (#2812)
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

## Comments

GK A (56) plan verdict, 2026-12-17: GO with changes P1–P6.

- (1) Import, don't copy, through public names in grid_readiness (`poc_sk_mva`, `poc_vn_kv`); a test pins the route's sk_mva, vn_kv and xr to the scorecard's PoC figures.
- (2) The stage record and per-unit spectrum entry move to 46c. Until then the verdict is a live read, never stored, never a judged criterion (no criteria_judged, no data_gaps join); the response says `recorded: false`, key set pinned.
- P1 I_L: the import-capacity proxy is named in the limit row's source, "import capacity as I_L (assumed; TDD optimistic)"; pq_check's own fallback shows its own source. Both branches tested.
- P2 indicative: verdict stays pass/fail/incomplete; payload carries `indicative: true` and the demo-spectra unit count; Guided never shows a bare "Pass". Tested true on the template, false with every spectrum supplied.
- P3 windows: missing or stale → [] and incomplete with the windows gap, never regenerated; `windows_state` current/stale/none each tested; a changed spec, setting or timezone reads stale.
- P4 read only: no write, no project lock, the run's own project dir throughout; basis problem and non-DC are 409 kinds in a tool-error-kinds.d fragment; chat-disposition, ACL, lock-policy and golden fragments as the tests require.
- P5 basis: tightened THD/Pst flips the verdict and the fingerprint; a basis change outside PQ leaves the verdict unchanged.
- P6 mutants: mutants.py on pq_view.py plus hand mutants on the stale → [] branch, the I_L proxy/fallback switch, the indicative flag and the pq_not_dc guard.

UX (52) placement verdict, 2026-12-17: GO (Guided under Load smoothing in Loads; Expert after Load smoothing in Campus electrical), conditions 1–8 checked on the PR.
