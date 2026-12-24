<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-48 The run check stops a run for a fault of a switched-off part

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E6-21
Rank: B proposed (the run is refused, no wrong figure); GK A confirms
Found by: second pass (18), reported 2026-12-24; not reproduced by the coordinator

A switched-off part with a fault, for example a free size without a cost, stops the run although it takes no part in it.

**Do:** reproduce first, and list which refusals of the run check look at switched-off parts. A refusal counts only parts that take part in the solve; a fault of a switched-off part becomes a note that names it. A fault that breaks the model build even when the part is off (see E3-12) stays a refusal. Test: each refusal with the part on and off.

**Also here (from #3362 / E3-12, 2026-12-24):** the check before a run still refuses a switched-off on/off unit that has a size to choose and no modules.
