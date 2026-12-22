<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-20 (A): the settings search says "already pass with margin" when it checked nothing

Status: needs-triage

**What is wrong.** The search for grid-forming settings leaves out the genset start (E4) and planned islanding (E6). When the island has no other scenario, no case is left. An empty list counts as "all pass", so the result is "unchanged" and the card says "The current settings already pass with margin: nothing to change."

**Numbers.** 20 MW critical load, one 22 MW genset, a 10 MW and a 5 MW battery, only the scenario "ups_bridged", lowest frequency allowed 48.2 Hz:

| | Result |
|---|---|
| Search | status "unchanged", achievable, 0 cases, 0 simulations |
| Frequency events of the same run | both hours fail: below 48.2 Hz at 0.42 s |
| Second route (`harness/e8_exact_e4.py 22 48.2`) | below 48.2 Hz at 0.41 s |

The recommendation file lists E4 under "excluded" and notes "no grid-forming converter in any case: nothing to tune". The headline still states a pass.

By reading, not run: the same happens when the solved grid connection is open at every island hour and no other event is left.

Run: copy `harness/e8_freq_cuts.py` and `harness/e8_tuning_no_case.py` to `pypsa-gui/backend/tests/` as `test_zz_e8_cuts.py` and `test_zz_e8_nocase.py`, then `E8_G=22 E8_FMIN=48.2 E8_B2=5 E8_ROCOF=8 E8_BLOCKS=10,10 E8_OUT=<file> python -m pytest -q -s tests/test_zz_e8_nocase.py`.

**Line at fault.** `gridspine/static/gfm_tuning.py` `recommend_gfm_settings`: `if all(ok for ok, _ in before) or gfm0 is None`, true for an empty list.

**Fix.** A status of its own for "no case", worded "nothing was checked: this run has no event these settings can change", with the failing events that were left out. Test: an empty case list never gives "unchanged".
