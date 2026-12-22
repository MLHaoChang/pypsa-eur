<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-18 (A): the frequency-cuts loop ends "all pass" while the genset start still fails

Status: needs-triage

**What is wrong.** The loop decides on the list of proposed cuts, not on the frequency events. A failing genset start (E4, "ups_bridged") never gets a cut, so it is not in that list. Once the other failures are fixed the list is empty, and the loop ends "all pass" with the trial verdict "pass".

**Numbers** (case `k1`: 20 MW critical load, one 22 MW genset, two pickup blocks of 10 MW, lowest frequency allowed 48.2 Hz, two hours):

| | Loop | Events of the same run | Second route |
|---|---|---|---|
| Genset start, both hours | "all pass", verdict "pass" | fails: below 48.2 Hz at 0.42 s | below 48.2 Hz at 0.41 s, lowest 48.11 Hz |

The second route is `harness/e8_exact_e4.py`, the swing equation and governor integrated with scipy, no app code. With a 25 MW genset both routes pass the start (lowest 48.34 Hz). Case `k3` (24 MW, 48.4 Hz) gives the same false "all pass".

**Who sees it.** Anyone who applies the cuts: the trial table and the line "The loop ended: all pass". The run's own summary lists both hours as failing, so the app contradicts itself. A sentence above the table says that these failures get no cut; it does not say that one is still there.

**How far it reaches.** The hub solve already refuses a genset fleet that is too small for the largest block's step, RoCoF or steady deviation. The lowest frequency has no such row, so that failure gets through.

By reading, not run, the same line also passes over: a UPS battery that is empty before the gensets are ready, a failing planned islanding (E6), an hour whose island power flow has no solution (E2, E3 and E5 are then not judged), and a missing `campus_freq_cuts.csv`.

Run: copy `harness/e8_freq_cuts.py` to `pypsa-gui/backend/tests/test_zz_e8_cuts.py`, then `E8_G=22 E8_FMIN=48.2 E8_B2=5 E8_ROCOF=8 E8_BLOCKS=10,10 E8_OUT=<file> python -m pytest -q tests/test_zz_e8_cuts.py`. Second route: `python harness/e8_exact_e4.py 22 48.2`.

**Line at fault.** `services/campus_island_cuts.py`: `_verdict(proposed)` and `if not proposed: stopped = "all pass"` in `apply_loop`; `gridspine/static/frequency.py` `cut_events` leaves E4 and E6 out on purpose.

**Fix.** Take the verdict from the run's frequency summary: failing hours, bridge failures, planned islanding not feasible, hours without an island power flow. "All pass" only when all of them are empty and the tables exist; otherwise "no cut can fix what still fails", naming the events and hours. Test: case `k1` does not end "all pass".

The branch `claude/gridspine-coherence-02-03-campus-follows-solve` changes this file but not these two lines.
