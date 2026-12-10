# Run sensitivities on the data-centre case never starts: 'unsaved edits', then 'differs from the open one'

Status: done (#2492, #2493)
Severity: major
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Data-centre template, Run study, the dispatch solve, 'Run the investment case' (NPV -17.78 m), Investment case > Run sensitivities. First answer: 'Not started: save the project first: the steps solve its saved copy, and it has unsaved edits', while the sidebar reads 'Saved' and the status bar '0 unsaved changes'. After pressing Save (header button), the answer becomes 'Not started: the saved project differs from the open one: save it first' and stays so on every retry (reproduced twice, clean solve, IC, save, run). Backend: POST /api/results/investment_case/sensitivities 409; `ics.saved_base` raises `StepStale` (fingerprint or `same_dispatch` differs between the saved copy and the live network).
The IPP case runs all 10 steps (about 10 s each), so the cause is specific to the data-centre network (a solved dispatch or campus result that does not round-trip through the saved file).

## Why it matters

The tornado is unreachable for the data-centre case: the user is told to save, saves, and is told the same again. The first message also contradicts the 'Saved' indicators.

## Suggested fix

Needs the owner of `services/ic_sensitivity.py` (GK B) to say which of the three checks fails on the DC network (`_network_input_fingerprint`, the assumption parts, `same_dispatch`) and why. Separately make the 'unsaved edits' test use the same dirty flag as the sidebar.

Shots: shots/04-dc-sensitivities-not-started.small.png

## Comments

**Diagnosis (2026-12-09, fingerprint-family session).** Two separate causes.

1. *"differs from the open one" — the failing check is `same_dispatch`.* Input fingerprint: equal. Assumption parts: only `dispatch` differs (excluded by design). `same_dispatch`: false, on one table, `storage_units_t.p`: live (168, 3), saved (168, 0). The data-centre template's three storage units (`ups_battery`, `bess_new`, `bess_smoothing_new`) never dispatch in this solve, so their `p` is all 0.0. PyPSA's exporter (`pypsa/network/io.py`, the `(dynamic[attr] != default).any()` filter) writes only columns that differ from the attribute default, so the saved file has no columns and reloads as an empty frame. `_same_table` compares shapes, so the solve can never match its own saved copy. The IPP case runs because its storage dispatches. Saving again doesn't help, because every save drops the columns again.
   Minimal reproduction (backend, no UI): `from_template/eh_datacenter`, then load, `POST /simulation/run`, save, `POST /results/investment_case`, then `POST /results/investment_case/sensitivities` returns 409 "the saved project differs from the open one". Run Study is not needed.
   Fix: `same_dispatch` reads a column missing on one side as the attribute's default, which is the exporter's own rule. Real differences still fail.
2. *"unsaved edits" while the sidebar reads "Saved".* The route refuses on `dirty_state.is_dirty` (`results_unsaved`, set by the solve). The status bar reads the same flag (`undo_info.unsaved`) and so shows "0 unsaved changes" (dirty, undo depth 0). The sidebar header card reads only `depth > 0` (`layout/Sidebar.tsx`) and shows "Saved". The flag is right: the solve's results were not saved. Fix: the sidebar uses `unsaved` like the status bar and every destructive guard. With no edits, the refusal and the status bar name what is unsaved (the results), not "edits".
