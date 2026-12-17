<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 48 Dynamic models in the PSS/E pack

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02, 42
Size: L
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend the .dyr writer so the pack can describe the assets of a gas-fired, battery-backed microgrid:

- gas-turbine and combined-cycle governors (GGOV1-class, with a steam-turbine lag for the combined-cycle unit);
- modern exciter and power-system-stabiliser records;
- WECC grid-forming records (REGFM-class), with the connection-order check done before they are written;
- a fuel-cell converter record, using the generic converter set;
- a DC load model, with a constant-power electronic share.

Parameters come from `templates/unit_params.py` with a source. Unknown order or fields are refused, not guessed.

## Acceptance

- Each record type writes and parses back to the same parameters (round-trip test)
- A unit without parameters is listed as missing in the README, not defaulted silently
- Grid-forming record order is checked against the public model documentation in a test
- The existing records are unchanged (golden test)
- Every parameter set cites a source or is marked as a placeholder

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/dyr_writer.py`, `templates/unit_params.py`, `wecc_generic.py`, `campus_bundle.py`

## Guided / Expert surfaces

- Expert: model assignment per unit in the case view
- Guided: a list of which units have a model and which are placeholders

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

Slicing (coordinator, 2026-12-17, PR-SIZE-1 / RETRO-1215-1): PR1 (this session) is GGOV1, a modern exciter and stabiliser, the fuel cell on the generic converter set, sourced unit_params, the README missing/placeholder list and a backend per-unit model-assignment table. PR2 is REGFM (pinned parameter list, record refused until a public PSS/E-order source exists) plus the DC load model. PR3 is the Expert/Guided UI, with UX review. The combined-cycle steam lag is a later slice (D4).

GK A (56) plan GO, 2026-12-17:

- D1 pins: every new model goes into MODEL_PIN with its ICON/CON counts, earliest version and sources, and is refused through `check_model`. A layout is pinned only where two independent public sources agree; a one-source pin is named in the PR body. PIN_NOTE applies. An unknown model or field is refused, never skipped.
- D2 exciter and PSS: pick the variant that D1 can pin; prefer ESST4B and PSS2B if both qualify. State which in the PR body.
- D3 GGOV1: Rselect and Flag are authored ICONs, each value pinned in a test. A PID or load-limit field with no source is a placeholder, never a zero.
- D4 CC steam lag: not stretched into GGOV1, and out of PR1, because a GT+ST split changes the RAW. In PR1 a CC unit is GGOV1 only, and the README says the steam-cycle lag is not modelled. In the later slice the ST governor gets no free droop (TGOV1/IEEEG1, response blocked or limited, labelled assumed).
- D5 sources: the loader refuses a set with no source. Placeholder sets may be written but are listed as `placeholder`, never `modelled`, in both the README and the table; one test checks that the two agree. A unit with no parameters is listed as missing and gets no record.
- D6 fuel cell: REGCA1+REECA1 through wecc_generic, assumed; REPCA1 only with a plant controller; never WT*. A test checks the exact record set.
- D7 byte identity: capture the golden .dyr and README from master before the change. A pack with no new-model units stays byte-identical for v33 and v35.
- D8 tests and mutants: a writer→parser round trip per new record type. Mutants cover each new pin count, the unpinned refusal, the placeholder/modelled label, the missing listing and the fuel-cell routing.

GK A addendum: ESST4B and IEEEST (two-source pins) satisfy D1/D2. The ICON/CON split is pinned by a test of the integer fields that GridPACK parses with atoi. The DC load model is refused by name and appears in the README and the table, with a test. The golden fixtures name master 527e1a23.
