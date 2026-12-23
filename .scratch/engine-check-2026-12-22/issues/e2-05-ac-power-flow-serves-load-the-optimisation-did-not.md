<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-05 The AC power flow serves load that the optimisation left unserved

Status: fix in #3152 (open)
Rank: B
Size: S

**What.** When the optimisation sheds load, the shed power is removed before the AC power flow but the load stays at its full value. The slack makes up the difference, above its own rating, and nothing on the result says so.

Two buses, load 20 MW, one 15 MW generator: the optimisation serves 15 MW and sheds 5. The flow reports the generator at 20.035 MW, 134 % of its rating, and the line carries 20 MW. The right flow for this dispatch carries 15 MW.

**Who sees it.** Load flow loadings, losses and voltages in every hour with unserved energy: the hours the user is most likely to look at.

**Line.** `pypsa-gui/backend/services/ac_pf_service.py:239-266` (`_strip_voll_slacks`) and `:344` (`_fix_dispatch_for_ac_pf`, which copies no served load). A phase line in the log names the removed units only when the strip happens here.

**Fix.** Reduce each load by its own shed power, at its power factor, for the flow. Report the slack's change against the optimisation per hour, and flag it when it passes the unit's rating.

**Test.** The case above gives 15 MW plus losses.
