# 01: Three limits the island load flow did not judge

Status: done

The first two faults were there before the fix of the loop that jumps between two values (branch `claude/island-flow-settle`), which left them open. All three are false passes: `island_flow` returned `viable=True`. `check_gate` reported the first two, but `frequency.py` does not call it. Branch `claude/island-flow-limits` fixes all three; the third was found there.

## 1. A grid-forming battery beside an isochronous genset

The limit loop in `gridspine/static/island_flow.py` visits only the sources on the slack. While an isochronous genset holds the frequency, a grid-forming battery keeps its dispatch and nobody checks its current.

Example (test campus of `tests/gridspine/test_island_flow.py`): isochronous GEN1, BESS1 with `i_max_pu` 1.0 at 20 MW, load 35 MW at pf 0.9, solar 10 MW, genset 5 MW. BESS1 carries 21.875 MVA, its limit at that voltage is 21.660 MVA. Result: `viable=True`.

The same holds for a source already held at its P limit: at 20 MW with `i_max_pu` 1.0 it was not checked either.

## 2. Frequency-watt takes P outside the unit's range

`_fw_delta` is capped at `fw_p_limit_mw` only.

Example: same campus, solar with frequency-watt (2 MW/Hz, no deadband, limit 5 MW), solar 0 MW, load 2 MW, genset 5 MW. The frequency rises by 0.174 Hz and the solar goes to -0.347 MW. Result: `viable=True`.

## 3. Solar, wind and fuel cells that form the grid rise above their dispatch

The P range of a grid-forming solar, wind or fuel cell unit was its rating. It has no more than its dispatch to give.

Example: grid-forming solar dispatched at 5 MW, load 25 MW, beside BESS1 and GEN1. It went to 10.05 MW. Result: `viable=True`.

## What to build

- `viable` itself becomes False, or the source is held at its limit and the others take the rest. `gate_ok` together with `viable` is only a stopgap until then.
- Frequency-watt on solar and wind stops at 0 MW and at the available power. The power cut off there moves to the other sources, or the case fails.
- List every reader of `viable`. Today: `island_hours.py` (`flow` table, `not_viable_hours`) and `frequency.py` (the island ΔP of E1, its source text, the island units).

## Tests

- A grid-forming battery beside an isochronous genset just below and just above its limit (load 32 MW gives 21.527 of 21.696 MVA; load 35 MW gives 21.875 of 21.660 MVA).
- Frequency-watt that stops at 0 MW, and at the available power.
- A grid-forming solar, wind or fuel cell unit stays at its dispatch.
- Before and after for the six templates with an island file. If one changes from viable to not viable, tell GK GridSpine before going on.

## Left open

Issue 02: an hour without an island operating point gets no E2, E3 or E5 row in the frequency study.
