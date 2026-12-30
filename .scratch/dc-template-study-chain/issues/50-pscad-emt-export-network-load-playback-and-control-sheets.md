<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 50 PSCAD/EMT export: network, load playback and control sheets

Status: ready-for-agent; partly done (#3038, #3108), checked 2026-12-30; left: The export now has the network and load playback; the remaining control-parameter sheets and the shaft model are not built.
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26
Size: L
Wave: W4
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend the EMT pack beyond a source, a schedule and a parameter list:

- the network and the dispatch point in a form an EMT tool can build from (a builder script, or the raw and dynamic files for a translation tool);
- sub-second load playback windows (from 06 and 07) as time-series files;
- control-parameter sheets for battery converters in grid-following and grid-forming mode (PLL, current loop, droop, virtual inertia), the fuel-cell converter, and gas machines with governors;
- the shaft model needed for sub-synchronous cases.

## Acceptance

- The network export matches the chain's network (bus and branch count test)
- Load-playback files match the source series sample for sample
- Every sheet field has a unit; missing values are listed in `to_be_supplied.csv`
- The pack carries the chain fingerprint
- Existing EMT pack tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/emt_pack.py`, `emt_workbook.py`, new `gridspine/handoff/emt_network.py`

## Guided / Expert surfaces

- Expert: export contents and the to-be-supplied list
- Guided: part of the download in the dynamics step

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

### GK A (65) plan GO, 2026-12-22 (verbatim, GK A (43))

GK A (65): DC 50 plan GO, with conditions E1–E10. Record this GO and E1–E10 verbatim under ## Comments in the DC 50 issue file before review (GK A (43)). PR-2 to PR-4 each get their own plan check; E9 previews what I'll ask there.

E1 (one branch set, the RAW's): branches.csv covers every branch element raw_writer writes, not only lines and 2-winding trafos. That includes series capacitors (net.impedance) with their bypass, and closed bus-bus switches (fused or written as a named tie). Open line or trafo switches take the element out, listed with why. Any table the writer does not export (trafo3w, dcline, xward, ward, shunt, impedance with shunt fields) refuses by name when it holds an in-service row, or is listed; never dropped silently (GK A (48)). Count test: branches.csv matches raw_writer's full branch set on test_campus, series capacitor included.

E2 (transformer impedance from the shared code): derive R/X from raw_writer.trafo_impedance (tap-adjusted, on the tapped side, CZ/CW as RAW writes them), converted to ohm on the HV winding's rated vn_hv_kv, not the bus vn_kv. Don't write a second vk/vkr formula. Write the tap position, tap side, tap step %, shift_degree and vector_group, and trafo `parallel`. Add to the hand case: vn_hv_kv ≠ bus vn_kv, a tap off neutral, and parallel 2, so a bus-kV, untapped or parallel-dropping mutant changes the literal (GK A (47) weighted-sum rule).

E3 (lines): include g_us_per_km, and parallel on R, X, B and G. Write r0/x0/c0 where the net holds them. Otherwise the zero-sequence columns read to_be_supplied with the element named; never 0 (an EMT fault study reads them).

E4 (dispatch point): injections are read from the same apply_hour copy the RAW uses, so the RAW and EMT of one bundle agree (test: per unit, p_mw equal across both writers). An out-of-service element is listed with why. A unit's q or vm setpoint that the net does not hold reads to_be_supplied, not a default.

E5 (fingerprint, GK A (61) 4 and the model_set_id pattern in emt_pack): chain_fingerprint enters the manifest only when given, as model_set_id does. An EMT pack written without it keeps master's manifest bytes, pinned by a test computed on master. Drop the "not supplied" literal. The README may say how to supply it.

E6 (pins): adding network/*.csv moves data_hash and the campus bundle's hash. Every pin you move is recomputed on master and on the base yourself, importing the worktree, with the moving commit named in its comment (GK A (49) 2, (39) 3). An EMT pack with no net given (standalone writer) writes no network files and keeps its bytes.

E7 (builder stub, GK A (61) 3): build_network.py uses only mhi.pscad automation calls you can cite from MHI's public documentation, each cited in a comment. Anything you cannot cite is a clearly marked TODO, never a guessed call. The README says the stub has not been run against PSCAD here.

E8 (units and read-back): every column header carries its unit (emt_workbook.header). The pack's read-back (if any) checks the new files the way it checks the existing ones. A read-back that newly checks files must not refuse packs master accepted (GK A2 (11)).

E9 (PR-2..4 preview): 07 → 06 playback fallback is visible per window, naming the source (GK A (48) G4-4). Downsampling, if any, is a block mean and records the largest step it hides (GK A (44)). Control-sheet values mirrored from .dyr drafts carry "(assumed …)" where the draft was assumed (GK A (63) 2), and a layout follows GK A (56) 2. Shaft data is seeded only from held torsional modes; the rest is to_be_supplied.

E10 (tests and mutants): your mutant list plus: bus-kV vs rated-kV base, untapped impedance, a series capacitor dropped, an open switch ignored, and chain_fingerprint emitted when None. Run mutants.py on emt_network.py and the changed part of emt_pack.py. List survivors and argue each against every entry point (GK A (63) 1). SAGC-1: generic engineering and template data only. One release-note fragment.

### GK A (66) ruling on E4, reactive setpoints, 2026-12-22 (PR-1, #3038)

Option A, empty cells. The dispatch hour holds P and status only, so each unit's Q (a STATCOM's included) and each shunt's step is written as an empty cell and listed in `to_be_supplied.csv` with that reason, and the README says so. A load's Q stays, since it comes from the power factor. `build_network.py` leaves a blank unset with a TODO, never 0.

### GK A (69) PR-2 plan GO with W1–W10, 2026-12-22 (verbatim)

GK A (69): DC 50 PR-2 plan GO, with conditions W1-W10. Record this verbatim under ## Comments in issue 50 before review. E1-E10 still apply.

Q1: (a), with W1 added. Q2: (a), with W4. Q3: (a), with W6.

W1 (downsampling keeps the event). A block mean from 0.02 s to 0.1 s removes the fast content the user chose 0.02 s to see. So when a window is averaged, also write `window-<i>-focus.csv`: the original samples at full resolution inside the window's `focus_s`, at most 36,000 of them, centred on the focus window if it is longer. `windows.csv` gives the start, end and count of that extract. The hidden step is the largest |difference| between two consecutive original samples, given separately for load, POC and BESS. The README says to use the focus file for fast events.
W2 (sample for sample). At or below 36,000 samples: a 07 window carries the stored CSV's numbers as text, unchanged; a 06 window writes floats with `repr`. The time column is index × resolution, never a running sum. The sign of BESS power is stated in the header or README and pinned by a test of load, BESS and POC on one sample.
W3 (what the playback drives). A window is the whole facility's load at the largest phase, while the EMT network holds one or more load elements. `windows.csv` or the README names the load element(s) it belongs to. With several, it says how it divides is to be supplied. Never imply that it can be put on one load as it stands. The dispatch-hour load shown beside it is the sum of those same elements.
W4 (the record cited travels with its name). A 64-hex value alone does not say which stage it pins, and `psse_status.json` does not leave the project with the pack. So the stage goes into the pack too: a `chain_stage` key beside `chain_fingerprint` in the EMT manifest, and the same in the PSS/E manifest. Both appear only when a fingerprint is given; one without the other refuses. In the EMT pack replace `str(chain_fingerprint)` with #3062's rule, exactly 64 lower-case hex, refused by name. Share the check, don't write a second one. The README says "planning record", not "dispatch record", while planning is what is cited.
W5 (freshness, one reader). Judge the record with `study_chain.chain_state` and a probe built from the privately loaded network, with its `matching` digest forms, not with a bare fingerprint compare: PyPSA drops all-zero series on save, so a reloaded network can hash differently. Test with a record pinned on a live network, then saved and reloaded, that still reads fresh. "Furthest" means the latest in STAGES order up to `dispatch` that is `done` and FRESH. A later stage that is stale, failed or running is named in the status beside the one cited, so an older citation is never silent. Records and network are read once per run, before the hours loop, so every bundle cites the same one.
W6 (known limit). The campus run is not marked stale. `psse_status.json` holds the 06 and 07 digests that the bundles used, and `windows.csv` holds them as well. File an issue: whoever shows or downloads the pack compares those digests and the chain fingerprint with the current ones, and says when the pack's playback is out of date. PR-3 does it, or the issue names who does.
W7 (never fail the study). `_psse_bundles` catches only ContractError and OSError. Every refusal your service can raise (CoolingPlantUnreadable, RunChanged, an unreadable store, a window that fails validation) becomes your module's named refusal and is recorded in the status, and the bundles are still written without the playback. No `except Exception`. One test per refusal, through the real `_psse_bundles`.
W8 (one consistent read). A 06 or 07 run can be replaced while you read it. After reading all windows, check again that both digests are still current (as `load_smoothing_view._unchanged` does). If not, retry once, then record the reason. Test it by swapping the stored run between the read and the check, not with a stub (GK A (61) 1).
W9 (reasons stay apart). none generated / out of date / connection ramp unknown / cooling plant unreadable / 07 load differs from 06 are five different texts, in `to_be_supplied.csv` and in the window row. A project that is not a data centre gets no row and no key.
W10 (bytes and size). Pins: your expectation is accepted for calls with None. A data-centre project's real bundle does change, so test the exact list of added files, keys and rows with everything else byte-equal to master. State the size of one bundle at default settings and at 0.02 s × 24 windows in the PR body. Read-back must accept packs written by master, and refuse an edited or missing playback file.

Mutants to add to your list: block mean to first sample, hidden step taken after averaging, focus extract off by one sample, 07 used when the loads differ, `done` but stale record cited, the stage name swapped, the second digest check removed.

#3062 is getting a new head (grid impedance in the system scripts, plus read-back asks). Take its keyword and hex check from master once it is merged; don't copy them from the branch. One PR, one release-note fragment, SAGC-1. Send me the full sha when it is ready. Because the pack now reads stored project files, a second pass is needed after my OK, and a short security look at the file reads.

### GK A (70) ruling on W5 and added conditions W5a–W5f, 2026-12-22 (verbatim)

GK A (70): DC 50 PR-2, ruling on W5: (a), as you built it. Keep the shared rule and add no second reader. It fails on the safe side: the record is not cited, and the status says so. Record this under ## Comments in issue 50, beside W5.

Conditions:
W5a. The text for such a record says that the network was edited or can't be matched to the record. It must not claim that the network changed, because in this case it did not.
W5b. The fingerprint issue names your three measured cases (marginal_cost 0, p_max_pu 1, q_set 0 in every hour), says that `chain_state` gives the same answer on a reloaded network, and says that recorded digests must keep matching. Name it in the PR body as a known limit.
W5c. The third test asserts the whole outcome: which earlier record is cited or that none is, the stage named under `later`, and the status text.

06 and 07 paired by snapshot: right, and needed. Three more points:
W5d. A window whose snapshot is missing from the 07 manifest's `schedule` gets its own reason, not "07 load differs from 06". A snapshot that appears twice is refused by name. Neither ever falls back to the index.
W5e. Match the snapshot with its period on a staged network, since the same hour exists in each period; add that test.
W5f. If other code pairs 06 and 07 by index (you say the inherited code did), check whether it is on master. If it is, file it with a repro or fix it here if it is the same function.

### PR-2 builder's notes on W5e and W5f, 2026-12-22

- W5e: neither the 06 nor the 07 manifest holds an investment period. Both runs' windows lie on the first phase's year (`dc_load_profile._basis_snapshots`), whatever periods the network has, so the full time stamp is the whole key and there is no period to match. A test pairs the windows of a project whose saved network has two periods. An hour that either run holds twice is refused by name, so a run that ever held one hour per period could not be paired by accident.
- W5f: `load_smoothing_view` on master pairs the two runs by index. It is filed with its figures as issue 86.

### GK A (74) change to the PR-2 plan: no averaging, 2026-12-22 (verbatim)

GK A (74): your approved DC 50 PR-2 plan changes in one point, agreed with the coordinator. Please build it while you wait for #3062, and record this message verbatim under ## Comments in issue 50.

**Why:** the owner's rule ACCURACY-FIRST-1 allows a simplification only when the data is missing or the computation would exceed the limit. Averaging a load window has neither reason: the samples exist, and I measured 0.9 s and 11 MB to write a full hour at 0.02 s (180,000 samples).

**The change:** every window is written sample for sample, at the resolution of its source, whatever its length.

**What it replaces**
- **W1, all of it:** no block mean, no `window-<i>-focus.csv`, no centring on the focus window. `MAX_SAMPLES`, `MAX_BLOCK` and the refusal of a window that cannot be averaged go too. In `windows.csv` the columns that only described the averaging go: `focus_file`, the three `focus_file_...` columns, `block_samples`, `source_resolution_s` and `source_samples`. Keep `resolution_s`, `samples`, `focus_start_s`, `focus_end_s` and `max_step_...` (the largest step between two consecutive samples, now one that the file shows); reword its description, since nothing is hidden. The averaging sentences in the README go.
- **W2, first sentence only:** "at or below 36,000 samples" goes. Every 07 window carries the stored CSV's numbers as text, and every 06 window writes floats with `repr`. The rest stays: time is index × resolution, and the battery's sign is stated and tested.
- **W10, the size line:** the PR body still gives the size of one bundle at default settings and at 0.02 s × 24 windows, now unaveraged, with the time to write it. The rest of W10 stays.
- **Mutants:** "block mean to first sample", "hidden step taken after averaging" and "focus extract off by one sample" go. Add "last sample dropped" and "every second sample written".

**Tests to add**
1. A full hour at 0.02 s, for a 06 and a 07 window: 180,000 rows, equal to the source sample for sample, first and last included.
2. The size and the time of that file. Assert the size within a bound you state. Print the time and put it in the PR body, but don't assert it: a wall-clock limit makes the test fail at random.

If the source itself was averaged or thinned before it reaches you (the smoothing run's stored windows, for example), tell me where; don't hide it. W3 to W9, W5a to W5f and E1 to E10 stay as they are. Send me the full sha when it is ready; the second pass and a short security look at the file reads follow my OK.

### PR-2 builder's note on the source of the samples, 2026-12-22

No source is averaged or thinned. The 06 run stores every sample as a float (`dc_hires_load.store_windows`). The 07 run stores every sample too, as text rounded to 6 decimals, 1 W (`load_smoothing.window_csv`); the pack carries that text.
