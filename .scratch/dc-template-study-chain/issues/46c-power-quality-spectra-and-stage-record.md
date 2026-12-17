<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46c Power-quality check: per-unit spectra and the check record

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A (study_chain engine), UX (surfaces)
Blocked by: 46b (#2812, merged)
Size: S–M
Wave: W2
Source: issue 46b, GK A (56) plan verdict (2) of 2026-12-17
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

46b serves the check as a live read on the template's assumed spectra. 46c adds:

1. **Per-unit spectrum entry.** A unit's spectrum is entered once, in the existing Assets `harmonic_spectrum` field of the network Load that carries it (`it_load` → UPS rectifiers, `cooling` → cooling drives). The auxiliary load has no Load, so it stays declared linear (assumed).
2. **Spectra already on the network.** The check reads the Load's `harmonic_spectrum` and `harmonic_source` first and falls back to the assumed topology and its demo shape. A stored value it cannot read is a per-unit gap and the unit goes unjudged, never onto the demo shape.
3. **Check record.** A POST records the check as a separate check record under the study chain's meta key (`checks.pq_check`). It is not a stage: it is not in STAGES or UPSTREAM, and no stage pins it. The record carries the verdict, the check's fingerprint, `criteria_judged` and the gaps. `record_state` is none, current, stale or unknown.
4. **Data gaps.** The recorded check's gaps (a missing spectrum, a missing short-circuit level) join `data_gaps.project_rows`.
5. **Links.** In PowerQualityCard, each "Missing: <input> >" opens the field that supplies it through fix-target navigation: the Assets spectrum field, and the S_k, voltage and X/R fields in Connection.

## Acceptance

- A network spectrum replaces the demo spectrum for its unit. The row's source says so, and its spectrum gap goes (test)
- A malformed stored spectrum is a per-unit gap, never a 500 and never a silent demo fallback (test)
- A recorded check reads current; changing a spectrum, a 06 window input or a basis limit reads stale (test)
- Recording the check leaves every stage's freshness and every downstream pin byte-identical (test)
- The recorded gaps appear in `project_rows` (test)
- Guided and Expert agree on the verdict, the record state and the gaps
- Existing pq_check, pq_view and screen tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `pypsa-gui/frontend/` or `.scratch/`.

`services/study_chain/pq_view.py`, `services/study_chain/record.py`, `services/study_chain/__init__.py`, `routers/study_chain.py`; frontend `pages/hubDesign/cards/PowerQualityCard.tsx`, `pages/hubDesign/powerQualityWords.ts`, `api/studyChain.ts`; shots `pypsa-gui/frontend/scripts/dc46-power-quality-shots.mjs`.

## Guided / Expert surfaces

- Guided and Expert: a "Missing: <input> >" link per gap to the input's home field (with the Back pill in Expert); a "Record check" button; a state chip (Not recorded, Recorded, Out of date) with a chip key

## Comments

GK A (56) plan verdict, 2026-12-17: GO with changes. Q1 (a), recording the "load" stage: NO. "load" is "Load and load-side BESS", upstream of time_base, planning, dynamics and report, and a PQ re-record would stale them all. Use (c): a separate check record beside the stage records (`checks/pq_check`), written with the same lock and atomic write. It is never in STAGES or UPSTREAM, and no stage pins it. data_gaps reads it with stage "load" for display only. Test that a PQ record leaves every stage's freshness and every downstream pin byte-identical. (b), a ninth stage, would be an owner question.
- Q2: `inputs.check` carries the live fingerprint (spec, hires settings and 06 windows digest, basis, network spectra). An fp that cannot be computed reads unknown, never fresh. A missing or unreadable record reads none; a record of the wrong shape reads stale (GK A (54) ruling 2). Stage records stay byte-identical.
- Item 1: validate a stored spectrum where it is saved (eh_columns) and where it is read; orders are integers ≥ 2 with no duplicates, magnitudes finite and ≥ 0; one test per refusal, NaN included; a bad read gives the per-unit gap. A network-spectrum row reads as supplied and is never indicative. Saving a spectrum moves the network fingerprint and the check fp. Auxiliary stays declared linear, assumed.
- Item 5: `recorded` is true only for a current record; `record_state` none/current/stale/unknown; KEYS pinned.
- POST: the write lock is held around the record write only. Kinds, lock-policy, chat-disposition, ACL and golden fragments are added. A fingerprint that moved between the build and the write is a 409, never a stale record.
- Q3: mutants.py on pq_check.py too; survivors in untouched code are reported as information.

UX (53) placement verdict, 2026-12-17: GO with conditions 1–8. No inline spectrum field: each spectrum gap is a "Missing: <input> >" link to the Assets field, with the Back pill in Expert. S_k, voltage and X/R link to Connection or project settings. Sources use `spectrumWords()` and the Assumed chip. State chips read Not recorded, Recorded and Out of date, with a chip key and a one-sentence cause and next action. Field errors are full sentences. Shots name each state, in Guided and Expert.
