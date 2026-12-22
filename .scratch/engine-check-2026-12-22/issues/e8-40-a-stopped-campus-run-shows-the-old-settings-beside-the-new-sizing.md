<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-40 (B): a campus run stopped before its purchases shows the old settings beside the new sizing

Status: needs-triage

**What is wrong.** The run publishes the new sizing, then buys, then saves its settings. When it is stopped, or the purchase is refused, the settings are not saved. The page data then hold the new sizing with the previous run's margin, and call it up to date.

**Numbers** (`harness/e8_campus_stopped.py`): a first run with a 20 % margin, then one with 60 %.

| Second run | Margin in the settings | Sizing shown | Up to date? |
|---|---|---|---|
| Stopped before the sizing | 20 % | 20 % | yes, right |
| **Stopped before the purchases** | **20 %** | **60 %** | **"yes"** |
| Finished | 60 % | 60 % | yes, right |

The purchases are cleared, as intended. The frequency-cuts loop reads these settings for its reruns, so it would go on with the old margin (read, not run). The joint optimisation asks for a finished purchase first (read).

**Line at fault.** `services/campus_electrical_service.py` `run`: `SETTINGS_FILE` is written last.

**Fix.** Write the settings together with the published run. Test: the second row shows 60 %.
